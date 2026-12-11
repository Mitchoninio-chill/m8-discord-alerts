import hashlib
import json
import os
import re
import urllib.parse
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



PANDASCORE_API = "https://api.pandascore.co"
PANDASCORE_TOKEN = os.environ.get("PANDASCORE_API_TOKEN", "").strip()


def pandascore_get(path, params=None):
    """Call PandaScore using the repository secret; never print the token."""
    if not PANDASCORE_TOKEN:
        return None
    query = urllib.parse.urlencode(params or {})
    url = f"{PANDASCORE_API}{path}" + (f"?{query}" if query else "")
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {PANDASCORE_TOKEN}",
            "Accept": "application/json",
            "User-Agent": "GentleMatesCalendar/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def pandascore_game_name(match):
    videogame = match.get("videogame") or {}
    title = match.get("videogame_title") or {}
    name = title.get("name") or videogame.get("name") or "Esport"
    aliases = {
        "Counter-Strike": "Counter-Strike 2",
        "CS:GO": "Counter-Strike 2",
        "Call of Duty": "Call of Duty",
        "Rocket League": "Rocket League",
        "VALORANT": "VALORANT",
    }
    return aliases.get(name, name)


def pandascore_opponents(match):
    names = []
    for entry in match.get("opponents") or []:
        opponent = entry.get("opponent") or {}
        name = opponent.get("name")
        if name:
            names.append(name)
    return " vs ".join(names) if names else (match.get("name") or "Adversaire à confirmer")


def fetch_pandascore_events(week_start, week_end):
    """Fetch all Gentle Mates team fixtures/results, including dynamically filled bracket opponents."""
    if not PANDASCORE_TOKEN:
        print("[PandaScore] Secret absent : conservation des calendriers ICS uniquement.")
        return []

    try:
        teams = pandascore_get(
            "/teams",
            {"search[name]": "Gentle Mates", "per_page": 100},
        ) or []
    except Exception as error:
        print(f"[PandaScore] Recherche des équipes impossible : {error}")
        return []

    gm_teams = [
        team for team in teams
        if "gentle mates" in (team.get("name") or "").casefold()
        and team.get("id") is not None
    ]
    if not gm_teams:
        print("[PandaScore] Aucune équipe Gentle Mates trouvée.")
        return []

    found = {}
    for team in gm_teams:
        try:
            matches = pandascore_get(
                f"/teams/{team['id']}/matches",
                {"per_page": 100, "sort": "-begin_at"},
            ) or []
            for match in matches:
                match_id = match.get("id")
                raw_date = match.get("scheduled_at") or match.get("begin_at")
                if not match_id or not raw_date:
                    continue
                try:
                    start = datetime.fromisoformat(raw_date.replace("Z", "+00:00")).astimezone(PARIS_TZ)
                except (TypeError, ValueError):
                    continue
                if not (week_start <= start < week_end):
                    continue
                found[match_id] = {
                    "start": start,
                    "game": pandascore_game_name(match),
                    "summary": pandascore_opponents(match),
                    "status": match.get("status") or "not_started",
                    "source": "PandaScore",
                }
        except Exception as error:
            print(f"[PandaScore] Matchs de {team.get('name', team['id'])} indisponibles : {error}")

    print(f"[PandaScore] {len(found)} matchs Gentle Mates trouvés dans la semaine.")
    return list(found.values())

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
    api_events = fetch_pandascore_events(week_start, week_end)
    # PandaScore complète les flux ICS avec les horaires/résultats mis à jour
    # et les adversaires qui se remplissent après les matchs précédents.
    for event in api_events:
        # PandaScore devient prioritaire pour un même jeu et une même journée :
        # ses heures et ses adversaires sont souvent plus précis que les ICS.
        same_day_game = [
            existing for existing in events
            if existing["start"].date() == event["start"].date()
            and existing["game"].casefold().split(":")[0]
                == event["game"].casefold().split(":")[0]
        ]
        if same_day_game:
            # Ne remplacer que les lignes qui semblent concerner Gentle Mates.
            gm_words = ("m8", "gentle mates", "paris")
            for existing in same_day_game:
                summary = existing["summary"].casefold()
                if any(word in summary for word in gm_words):
                    events.remove(existing)
        events.append(event)
    # Afficher toute la semaine, y compris les matchs déjà joués :
    # cela évite de faire disparaître les rencontres du jour après leur heure.
    weekly_events = [
        event for event in events
        if week_start <= event["start"] < week_end
    ]
    weekly_events.sort(key=lambda event: event["start"])

    lines = [
        "CALENDRIER HEBDOMADAIRE — GENTLE MATES",
        f"Semaine : {monday.strftime('%d/%m/%Y')} au {sunday.strftime('%d/%m/%Y')}",
        "",
    ]

    for day_index, day_name in enumerate(DAYS_FR):
        day_date = monday + timedelta(days=day_index)
        day_events = [
            event for event in weekly_events
            if event["start"].date() == day_date
        ]

        if day_events:
            for event in day_events:
                opponent = event["summary"].strip()
                lines.append(
                    f"{day_name} {day_date.strftime('%d/%m')}  |  "
                    f"{event['start'].strftime('%H:%M')}  |  "
                    f"{event['game']}  |  {opponent}"
                )
        else:
            lines.append(
                f"{day_name} {day_date.strftime('%d/%m')}  |  Aucun match annoncé"
            )

    lines.extend([
        "",
        "Sources : PandaScore (matchs et résultats selon couverture) + calendriers ICS COD, CS2, Rocket League, VALORANT et VALORANT GC.",
        "Horaires : heure de Paris.",
    ])

    # Deux espaces avant chaque retour forcent l'affichage sur une nouvelle
    # ligne dans les rendus Markdown d'embed Discord.
    description = "  \n".join(lines)
    # Un nouvel identifiant RSS est créé uniquement si le calendrier change,
    # pour que MEE6 publie une mise à jour sans répéter le même contenu.
    content_hash = hashlib.sha256(description.encode('utf-8')).hexdigest()
    guid = hashlib.sha256(
        f"gentle-mates-calendar-v4:{monday}:{content_hash}".encode("utf-8")
    ).hexdigest()

    return {
        "title": f"Gentle Mates — Calendrier du {monday.strftime('%d/%m/%Y')}",
        "link": "",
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
        *( [f"<link>{escape(item['link'])}</link>"] if item.get("link") else [] ),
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
