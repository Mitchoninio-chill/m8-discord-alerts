import hashlib
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo


FEED_OUTPUT = "feed-calendrier.xml"
FEED_HOME = "https://www.gentlemates.com/"
PARIS_TZ = ZoneInfo("Europe/Paris")

# Calendriers Gentle Mates disponibles dans le dépôt public esport_ics.
# La couverture actuellement vérifiée est limitée à ces cinq disciplines.
CALENDAR_FEEDS = {
    "Call of Duty": (
        "https://raw.githubusercontent.com/snutij/esport_ics/main/"
        "ics/call_of_duty_mw/paris-gentle-mates.ics"
    ),
    "Counter-Strike 2": (
        "https://raw.githubusercontent.com/snutij/esport_ics/main/"
        "ics/counter_strike/gentle-mates.ics"
    ),
    "Rocket League": (
        "https://raw.githubusercontent.com/snutij/esport_ics/main/"
        "ics/rocket_league/gentle-mates.ics"
    ),
    "VALORANT": (
        "https://raw.githubusercontent.com/snutij/esport_ics/main/"
        "ics/valorant/gentle-mates.ics"
    ),
    "VALORANT Game Changers": (
        "https://raw.githubusercontent.com/snutij/esport_ics/main/"
        "ics/valorant/gentle-mates-gc.ics"
    ),
}

DAYS_FR = [
    "LUNDI", "MARDI", "MERCREDI", "JEUDI",
    "VENDREDI", "SAMEDI", "DIMANCHE",
]


def unescape_ics(value):
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    ).strip()


def parse_ics_datetime(property_line):
    name_and_params, value = property_line.split(":", 1)
    params = {}
    for part in name_and_params.split(";")[1:]:
        if "=" in part:
            key, param_value = part.split("=", 1)
            params[key.upper()] = param_value.strip('"')

    value = value.strip()
    tzid = params.get("TZID", "Europe/Paris")

    if re.fullmatch(r"\d{8}", value):
        parsed = datetime.strptime(value, "%Y%m%d").replace(
            tzinfo=ZoneInfo(tzid)
        )
    else:
        is_utc = value.endswith("Z")
        value = value.rstrip("Z")
        fmt = "%Y%m%dT%H%M%S" if len(value) == 15 else "%Y%m%dT%H%M"
        parsed = datetime.strptime(value, fmt).replace(
            tzinfo=timezone.utc if is_utc else ZoneInfo(tzid)
        )

    return parsed.astimezone(PARIS_TZ)


def parse_ics_events(raw, game):
    raw_lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = []
    for line in raw_lines:
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)

    events = []
    current = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            if current.get("start") and current.get("summary"):
                current["game"] = game
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            prop_name = line.split(":", 1)[0].split(";", 1)[0].upper()
            value = line.split(":", 1)[1]
            if prop_name == "DTSTART":
                current["start"] = parse_ics_datetime(line)
            elif prop_name in ("SUMMARY", "DESCRIPTION"):
                current[prop_name.lower()] = unescape_ics(value)

    return events


def fetch_one_feed(game, url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 GentleMatesWeeklyCalendar/1.0"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8-sig")
    events = parse_ics_events(raw, game)
    return game, events


def fetch_all_events():
    all_events = []
    successful = 0
    errors = []

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {
            pool.submit(fetch_one_feed, game, url): game
            for game, url in CALENDAR_FEEDS.items()
        }
        for future in as_completed(futures):
            game = futures[future]
            try:
                source_game, events = future.result()
                successful += 1
                all_events.extend(events)
                print(f"[Calendrier] {source_game}: {len(events)} événements lus")
            except Exception as error:
                errors.append(f"{game}: {error}")
                print(f"[Calendrier] Source indisponible ({game}) : {error}")

    if successful == 0:
        raise RuntimeError(
            "Aucune source de calendrier n'a répondu : " + " | ".join(errors)
        )

    return all_events


def build_calendar_item():
    now_utc = datetime.now(timezone.utc)
    now_paris = now_utc.astimezone(PARIS_TZ)
    monday = (now_paris - timedelta(days=now_paris.weekday())).date()
    sunday = monday + timedelta(days=6)

    week_start = datetime.combine(monday, datetime.min.time(), PARIS_TZ)
    week_end = datetime.combine(
        sunday + timedelta(days=1), datetime.min.time(), PARIS_TZ
    )

    events = fetch_all_events()
    weekly_events = [
        event for event in events
        if now_paris <= event["start"] < week_end
        and event["start"] >= week_start
    ]
    weekly_events.sort(key=lambda event: event["start"])

    lines = [
        "**📅 CALENDRIER HEBDOMADAIRE — GENTLE MATES**",
        f"**Semaine du {monday.strftime('%d/%m/%Y')} au {sunday.strftime('%d/%m/%Y')}**",
        "",
    ]

    for day_index, day_name in enumerate(DAYS_FR):
        day_date = monday + timedelta(days=day_index)
        day_events = [
            event for event in weekly_events
            if event["start"].date() == day_date
        ]
        lines.append(f"**{day_name} {day_date.strftime('%d/%m')}**")

        if not day_events:
            lines.append("Aucun match annoncé dans les calendriers suivis.")
        else:
            for event in day_events:
                lines.append(
                    f"• **{event['start'].strftime('%H:%M')}** — "
                    f"**{event['game']}** : {event['summary']}"
                )
                competition = (event.get("description") or "").split("\n", 1)[0].strip()
                if competition:
                    lines.append(f"  Compétition : {competition[:180]}")

        lines.append("")

    if not weekly_events:
        lines.extend([
            "**Aucun match à venir n'est actuellement annoncé cette semaine "
            "dans les calendriers suivis.**",
            "",
        ])

    lines.extend([
        "**Disciplines couvertes actuellement :** Call of Duty, Counter-Strike 2, "
        "Rocket League, VALORANT et VALORANT Game Changers.",
        "**Horaires :** heure de Paris.",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ])

    description = "\n".join(lines)
    guid = hashlib.sha256(
        f"gentle-mates-weekly-calendar-v1:{monday}".encode("utf-8")
    ).hexdigest()

    return {
        "title": f"📅 Gentle Mates — Calendrier du {monday.strftime('%d/%m/%Y')}",
        "link": FEED_HOME,
        "description": description,
        "guid": guid,
        "published": now_utc,
    }


def create_rss(item):
    now = datetime.now(timezone.utc)
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "<channel>",
        "<title>Gentle Mates — Calendrier hebdomadaire</title>",
        "<description>Matchs Gentle Mates du lundi au dimanche, horaires de Paris.</description>",
        f"<link>{escape(FEED_HOME)}</link>",
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>",
        "<item>",
        f"<title>{escape(item['title'])}</title>",
        f"<link>{escape(item['link'])}</link>",
        f"<description>{escape(item['description'])}</description>",
        f"<guid isPermaLink=\"false\">{item['guid']}</guid>",
        f"<pubDate>{format_datetime(now)}</pubDate>",
        "</item>",
        "</channel>",
        "</rss>",
        "",
    ])


def main():
    item = build_calendar_item()
    with open(FEED_OUTPUT, "w", encoding="utf-8") as file:
        file.write(create_rss(item))
    print(f"Calendrier enregistré : {FEED_OUTPUT}")
    print(item["description"])


if __name__ == "__main__":
    main()
