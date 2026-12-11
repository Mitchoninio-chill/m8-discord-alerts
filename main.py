
import hashlib
import html
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from email.utils import format_datetime

import feedparser


# ============================================================
# CONFIGURATION
# ============================================================

FEED_FILES = {
    "actualites": "feed-actualites.xml",
    "matchs": "feed-matchs.xml",
    "transferts": "feed-transferts.xml",
    "calendrier": "feed-calendrier.xml",
}

MAX_AGE = {
    "actualites": 30,
    "matchs": 14,
    "transferts": 45,
}

GOOGLE_NEWS_URL = (
    "https://news.google.com/rss/search?q={query}"
    "&hl={lang}&gl={country}&ceid={country}:{lang}"
)

SEARCHES = {
    "actualites": [
        '"Gentle Mates" esports',
        '"Gentle Mates" actualité OR interview',
        '"Gentle Mates" Rainbow Six OR Valorant OR esport',
    ],
    "matchs": [
        '"Gentle Mates" match OR vs OR contre',
        '"Gentle Mates" résultats OR score OR calendrier',
        '"Gentle Mates" fixtures OR results OR schedule',
    ],
    "transferts": [
        '"Gentle Mates" transfert OR recrute OR rejoint OR signe',
        '"Gentle Mates" roster OR signing OR joins OR leaves',
        '"Gentle Mates" roster reveal OR transfer OR departure',
    ],
}

LANGUAGES = [
    ("fr", "FR"),
    ("en", "US"),
]

GAME_KEYWORDS = [
    "valorant",
    "counter strike",
    "counter-strike",
    "cs2",
    "csgo",
    "call of duty",
    "fortnite",
    "rocket league",
    "rainbow six",
    "rainbow six siege",
    "league of legends",
    "tft",
    "teamfight tactics",
    "age of empires",
    "apex legends",
    "overwatch",
    "ea sports fc",
    "trackmania",
    "super smash",
]

# Annonces de transferts et changements de roster.
TRANSFER_KEYWORDS = [
    "transfert",
    "transfers",
    "transfer",
    "transferred",
    "signed",
    "signing",
    "signs",
    "joins",
    "joined",
    "join",
    "leaves",
    "left",
    "departure",
    "depart",
    "arrivee",
    "arrive",
    "recrute",
    "recrutement",
    "nouveau joueur",
    "nouvelle joueuse",
    "nouveau coach",
    "nouvel entraineur",
    "nouveau capitaine",
    "quitte",
    "depart de",
    "annonce son depart",
    "annonce son arrivee",
    "complete roster",
    "completed roster",
    "roster reveal",
    "roster announcement",
    "reveals roster",
    "announces roster",
    "devoile ses rosters",
    "devoile son roster",
    "recrute",
    "roster 2027",
]

# Expressions précises pour les annonces de composition.
ROSTER_ANNOUNCEMENT_PHRASES = [
    "devoile ses rosters",
    "devoile son roster",
    "confirms valorant roster",
    "confirm valorant roster",
    "reveal 2027 valorant roster",
    "confirm roster",
    "completed roster",
    "complete roster",
    "roster reveal",
    "roster announcement",
    "announces roster",
    "reveals roster",
    "recrute",
    "recrutement",
]

MATCH_KEYWORDS = [
    "match",
    "matches",
    "vs",
    "versus",
    "contre",
    "live score",
    "score on",
    "fixtures",
    "schedule",
    "calendrier",
    "will face",
    "face off",
    "takes on",
]

NEWS_KEYWORDS = [
    "actualite",
    "actualites",
    "interview",
    "explique",
    "annonce",
    "esport",
    "esports",
    "tournament",
    "tournoi",
    "major",
    "championship",
    "championnat",
    "analyse",
    "revele",
    "devoile",
    "pourquoi",
    "comment",
    "ambition",
    "projet",
    "developpement",
]

# Exclusions des sites et contenus liés aux paris.
BETTING_KEYWORDS = [
    "betting",
    "bet",
    "odds",
    "paris sportifs",
    "pronostic",
    "pronostics",
    "cotes",
    "casino",
    "gambling",
    "bonus",
    "bookmaker",
    "prediction market",
    "prediction markets",
    "esports prediction",
    "prediction",
    "market",
]

BETTING_DOMAINS = [
    "robinhood.com",
    "coinbase.com",
]

# Rumeurs : elles sont conservées, mais identifiées dans le flux.
RUMOR_KEYWORDS = [
    "sources:",
    "source:",
    "set to join",
    "expected to join",
    "reportedly",
    "rumour",
    "rumor",
    "would join",
    "devrait rejoindre",
    "selon nos informations",
]

# Titres rétrospectifs à exclure des transferts.
RETROSPECTIVE_PHRASES = [
    "quand boaster annoncait",
    "annoncait son transfert",
    "retour sur",
    "avait rejoint",
    "avait signe",
    "ancien transfert",
]


# ============================================================
# NORMALISATION
# ============================================================

def normalize(text):
    text = unicodedata.normalize("NFKD", text)
    text = "".join(
        char for char in text
        if not unicodedata.combining(char)
    )
    text = text.lower()
    text = text.replace("’", "'")
    return text


def contains_keyword(text, keywords):
    text = normalize(text)

    for keyword in keywords:
        keyword = normalize(keyword.strip())

        if not keyword:
            continue

        pattern = (
            r"(?<!\w)"
            + re.escape(keyword)
            + r"(?!\w)"
        )

        if re.search(pattern, text):
            return True

    return False


def mentions_gentle_mates(title):
    title = normalize(title)

    return (
        "gentle mates" in title
        or "gentlemates" in title
    )


# ============================================================
# FILTRES
# ============================================================

def is_betting(title, url):
    title = normalize(title)
    url = normalize(url)

    if contains_keyword(title, BETTING_KEYWORDS):
        return True

    return any(domain in url for domain in BETTING_DOMAINS)


def is_retrospective(title):
    title = normalize(title)

    return any(
        phrase in title
        for phrase in RETROSPECTIVE_PHRASES
    )


def is_roster_announcement(title):
    return contains_keyword(
        title,
        ROSTER_ANNOUNCEMENT_PHRASES
    )


def is_transfer(title):
    title = normalize(title)

    if is_retrospective(title):
        return False

    return (
        is_roster_announcement(title)
        or contains_keyword(title, TRANSFER_KEYWORDS)
    )


def is_rumor(title):
    return contains_keyword(title, RUMOR_KEYWORDS)


def is_map_result(title):
    title = normalize(title)

    # Les résultats détaillés d'une map/manche ne doivent pas être publiés.
    return bool(
        re.search(r"\bmap\s*\d+\b", title)
        or re.search(r"\b(?:game|manche)\s*\d+\b", title)
    )


def is_match_related(title):
    title = normalize(title)

    # Un score final écrit directement dans le titre : Gentle Mates 3-1 Team X.
    has_score = bool(
        re.search(r"\b\d+\s*[-–—:]\s*\d+\b", title)
    )

    return (
        has_score
        or contains_keyword(title, MATCH_KEYWORDS)
    )


def is_match(title):
    title = normalize(title)

    # Écarter les saisons anciennes, mais garder les rencontres de 2026 et 2027.
    if re.search(r"\b20(?:0\d|1\d|2[0-5])\b", title):
        return False

    if contains_keyword(title, BETTING_KEYWORDS):
        return False

    if is_map_result(title):
        return False

    # Les articles de bilan de tournoi ne sont pas des fiches de rencontre.
    recap_phrases = [
        "file en demi-finale",
        "lower bracket",
        "joue sa survie",
        "deja eliminee",
        "deja elimine",
        "elimine du",
        "elimine de",
        "reaches the semifinals",
        "into the semifinals",
        "advances to the semifinals",
    ]

    if any(phrase in title for phrase in recap_phrases):
        return False

    return is_match_related(title)


def is_relevant(title, url, category):
    title = normalize(title)

    if not mentions_gentle_mates(title):
        return False

    if is_betting(title, url):
        return False

    # Transferts et annonces de roster.
    if category == "transferts":
        return is_transfer(title)

    # Matchs et résultats.
    if category == "matchs":
        if is_transfer(title):
            return False

        return is_match(title)

    # Actualités générales : ne jamais y mélanger une fiche de match,
    # un score final ou un résultat détaillé par map.
    if category == "actualites":
        if is_transfer(title):
            return False

        if is_match_related(title):
            return False

        return (
            contains_keyword(title, NEWS_KEYWORDS)
            or contains_keyword(title, GAME_KEYWORDS)
        )

    return False


# ============================================================
# RECUPERATION DES DATES
# ============================================================

def get_entry_date(entry):
    parsed = entry.get("published_parsed")

    if not parsed:
        parsed = entry.get("updated_parsed")

    if not parsed:
        return None

    return datetime(
        parsed.tm_year,
        parsed.tm_mon,
        parsed.tm_mday,
        parsed.tm_hour,
        parsed.tm_min,
        parsed.tm_sec,
        tzinfo=timezone.utc,
    )


# ============================================================
# GOOGLE NEWS
# ============================================================

def fetch_feed(query, lang, country):
    encoded_query = urllib.parse.quote(query)

    url = GOOGLE_NEWS_URL.format(
        query=encoded_query,
        lang=lang,
        country=country,
    )

    for attempt in range(3):
        try:
            feed = feedparser.parse(url)
            status = getattr(feed, "status", 200)

            if status == 429 or status >= 500:
                wait = 2 * (attempt + 1)

                print(
                    f"HTTP {status}, nouvel essai "
                    f"dans {wait} secondes"
                )

                time.sleep(wait)
                continue

            if status >= 400:
                print(f"Erreur HTTP {status} pour {query}")
                return []

            return feed.entries

        except Exception as error:
            print(f"Erreur RSS : {error}")
            time.sleep(2 * (attempt + 1))

    return []


# ============================================================
# TRADUCTION AUTOMATIQUE EN FRANCAIS
# ============================================================

_TRANSLATION_CACHE = {}


class TranslationError(Exception):
    """La traduction française obligatoire n'a pas pu être obtenue."""


def translate_to_french(text):
    """Traduit obligatoirement en français ; échoue après trois tentatives."""
    text = (text or "").strip()

    if not text:
        return ""

    if text in _TRANSLATION_CACHE:
        return _TRANSLATION_CACHE[text]

    query = urllib.parse.urlencode({
        "client": "gtx",
        "sl": "auto",
        "tl": "fr",
        "dt": "t",
        "q": text[:4500],
    })
    url = "https://translate.googleapis.com/translate_a/single?" + query
    last_error = None

    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 GentleMatesRSS/1.1"}
            )

            with urllib.request.urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))

            translated = "".join(
                part[0]
                for part in (payload[0] or [])
                if part and part[0]
            ).strip()

            source_language = str(payload[2]).lower() if len(payload) > 2 else ""

            if not translated:
                raise TranslationError("Le service n'a renvoyé aucune traduction.")

            # Si le service identifie une langue autre que le français mais
            # renvoie le texte anglais inchangé, on refuse de le publier.
            if source_language not in ("fr", "fr-fr") and translated == text:
                raise TranslationError("Le texte n'a pas été traduit en français.")

            _TRANSLATION_CACHE[text] = translated
            return translated

        except Exception as error:
            last_error = error
            print(
                f"Traduction FR échouée (essai {attempt + 1}/3) : {error}"
            )
            if attempt < 2:
                time.sleep(2 * (attempt + 1))

    raise TranslationError(
        f"Traduction française obligatoire impossible : {last_error}"
    )


def detect_game(text):
    text = normalize(text)

    game_names = [
        ("VALORANT", ["valorant"]),
        ("Counter-Strike 2", ["counter strike", "counter-strike", "cs2", "csgo"]),
        ("Call of Duty", ["call of duty"]),
        ("Rainbow Six Siege", ["rainbow six"]),
        ("Rocket League", ["rocket league"]),
        ("League of Legends", ["league of legends"]),
        ("Fortnite", ["fortnite"]),
        ("Apex Legends", ["apex legends"]),
        ("Overwatch", ["overwatch"]),
        ("Trackmania", ["trackmania"]),
    ]

    for name, keywords in game_names:
        if contains_keyword(text, keywords):
            return name

    return "Non précisé"


# ============================================================
# CONSTRUCTION DES ARTICLES
# ============================================================

GUID_FORMAT_VERSION = "discord-markdown-v2"


def make_guid(url):
    return hashlib.sha256(
        f"{GUID_FORMAT_VERSION}:{url}".encode("utf-8")
    ).hexdigest()


def clean_description(description):
    description = re.sub(
        r"<[^>]+>",
        " ",
        description or ""
    )

    description = html.unescape(description)

    return " ".join(description.split())


def build_item(entry, category):
    original_title = entry.get("title", "").strip()
    url = entry.get("link", "").strip()

    if not original_title or not url:
        return None

    if not is_relevant(original_title, url, category):
        return None

    published = get_entry_date(entry)

    if not published:
        return None

    age_limit = datetime.now(timezone.utc) - timedelta(
        days=MAX_AGE[category]
    )

    if published < age_limit:
        return None

    original_summary = clean_description(
        entry.get("summary", "")
    )

    # La publication est bloquée si la traduction obligatoire échoue :
    # aucun titre ou résumé anglais ne doit être envoyé dans Discord.
    try:
        title_fr = translate_to_french(original_title)
        summary_fr = translate_to_french(original_summary)
    except TranslationError as error:
        print(
            f"[{category}] Article ignoré : traduction française obligatoire "
            f"indisponible ({original_title}) — {error}"
        )
        return None

    labels = {
        "actualites": "📰 ACTUALITÉ GENTLE MATES",
        "matchs": "🎮 MATCH GENTLE MATES",
        "transferts": "🔄 TRANSFERT / ROSTER GENTLE MATES",
    }

    lines = [
        f"**{labels[category]}**",
        "",
        f"**Information :** {title_fr}",
    ]

    game = detect_game(original_title + " " + original_summary)
    if game != "Non précisé":
        lines.append(f"**Jeu :** {game}")

    if category == "matchs":
        score = re.search(
            r"(?<!\d)(\d+)\s*[-–—:]\s*(\d+)(?!\d)",
            original_title
        )
        if score:
            lines.append(
                f"**Score mentionné par la source :** "
                f"{score.group(1)} – {score.group(2)}"
            )

        lines.append(
            "**À noter :** résultat ou information de match "
            "rapporté par la source ; ce flux ne constitue pas un tableau "
            "de score en direct."
        )

    if category == "transferts":
        if is_rumor(original_title):
            lines.append(
                "**Statut :** ⚠️ Rumeur — information à confirmer"
            )
        else:
            lines.append(
                "**Statut :** Information publiée — confirmation officielle "
                "à vérifier auprès du club ou du joueur."
            )

    if summary_fr:
        lines.extend(["", f"**Résumé :** {summary_fr}"])
    elif original_summary:
        # Garde-fou : cette branche ne doit pas publier de résumé non traduit.
        raise TranslationError("Résumé non traduit : publication interdite.")
    else:
        lines.extend([
            "",
            "**Résumé :** aucun résumé détaillé fourni par la source."
        ])

    lines.extend([
        "",
        f"**Publication :** {published.strftime('%d/%m/%Y à %H:%M UTC')}",
        f"**Source :** [Consulter l’article original]({url})",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ])

    description = "\n".join(lines)

    return {
        "title": title_fr,
        "link": url,
        "description": description,
        "published": published,
        "guid": make_guid(url),
    }


# ============================================================
# CREATION DU XML
# ============================================================

def xml_escape(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def create_rss(items, title, description):
    now = datetime.now(timezone.utc)

    rss = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "<channel>",
        f"<title>{xml_escape(title)}</title>",
        f"<description>{xml_escape(description)}</description>",
        "<link>https://www.gentlemates.com/</link>",
        f"<lastBuildDate>{format_datetime(now)}</lastBuildDate>",
    ]

    for item in items:
        rss.extend([
            "<item>",
            f"<title>{xml_escape(item['title'])}</title>",
            f"<link>{xml_escape(item['link'])}</link>",
            f"<description>{xml_escape(item['description'])}</description>",
            f"<guid isPermaLink=\"false\">{item['guid']}</guid>",
            # RSS date marks when this formatted alert is emitted; the original article date stays in the description.
            f"<pubDate>{format_datetime(now)}</pubDate>",
            "</item>",
        ])

    rss.extend([
        "</channel>",
        "</rss>",
    ])

    return "\n".join(rss)


# ============================================================
# CALENDRIER HEBDOMADAIRE DES MATCHS
# ============================================================

# Flux ICS publics actualisés par le projet esport_ics.
# La couverture actuellement vérifiée comprend COD, CS2, Rocket League,
# VALORANT et VALORANT Game Changers. Les autres équipes ne sont pas
# considérées comme couvertes tant qu'une source fiable n'est pas validée.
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
CALENDAR_FEED_HOME = "https://github.com/snutij/esport_ics"
PARIS_TZ = ZoneInfo("Europe/Paris")
FRENCH_DAYS = [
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
    parts = name_and_params.split(";")
    for part in parts[1:]:
        if "=" in part:
            key, param_value = part.split("=", 1)
            params[key.upper()] = param_value.strip('"')

    value = value.strip()
    tzid = params.get("TZID", "Europe/Paris")

    if re.fullmatch(r"\\d{8}", value):
        parsed = datetime.strptime(value, "%Y%m%d").replace(
            tzinfo=ZoneInfo(tzid)
        )
    else:
        utc_value = value.endswith("Z")
        value = value.rstrip("Z")
        fmt = "%Y%m%dT%H%M%S" if len(value) == 15 else "%Y%m%dT%H%M"
        parsed = datetime.strptime(value, fmt)
        parsed = parsed.replace(
            tzinfo=timezone.utc if utc_value else ZoneInfo(tzid)
        )

    return parsed.astimezone(PARIS_TZ)


def parse_ics_events(raw, game):
    raw_lines = raw.replace("\\r\\n", "\\n").replace("\\r", "\\n").split("\\n")
    lines = []
    for line in raw_lines:
        if line.startswith((" ", "\\t")) and lines:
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


def fetch_match_calendars():
    events = []
    successful_sources = 0
    errors = []

    for game, url in CALENDAR_FEEDS.items():
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 GentleMatesCalendar/2.0"},
            )
            with urllib.request.urlopen(request, timeout=25) as response:
                raw = response.read().decode("utf-8-sig")

            source_events = parse_ics_events(raw, game)
            events.extend(source_events)
            successful_sources += 1
            print(f"[Calendrier] {game}: {len(source_events)} événements lus")
        except Exception as error:
            errors.append(f"{game}: {error}")
            print(f"[Calendrier] Source indisponible ({game}) : {error}")

    if successful_sources == 0:
        raise RuntimeError(
            "Aucune source de calendrier n'a répondu : " + " | ".join(errors)
        )

    return events


def build_weekly_calendar_item():
    now_utc = datetime.now(timezone.utc)
    now_paris = now_utc.astimezone(PARIS_TZ)
    monday = (now_paris - timedelta(days=now_paris.weekday())).date()

    # Le calendrier de la nouvelle semaine est publié le lundi à partir de 08 h.
    if now_paris.weekday() == 0 and now_paris.hour < 8:
        monday -= timedelta(days=7)

    sunday = monday + timedelta(days=6)
    week_start = datetime.combine(monday, datetime.min.time(), PARIS_TZ)
    week_end = datetime.combine(
        sunday + timedelta(days=1), datetime.min.time(), PARIS_TZ
    )

    events = fetch_match_calendars()
    weekly_events = [
        event for event in events
        if week_start <= event["start"] < week_end
    ]
    weekly_events.sort(key=lambda event: event["start"])

    lines = [
        "**📅 CALENDRIER HEBDOMADAIRE — GENTLE MATES**",
        f"**Semaine du {monday.strftime('%d/%m/%Y')} "
        f"au {sunday.strftime('%d/%m/%Y')}**",
        "",
    ]

    for day_index, day_name in enumerate(FRENCH_DAYS):
        day_date = monday + timedelta(days=day_index)
        day_events = [
            event for event in weekly_events
            if event["start"].date() == day_date
        ]
        lines.append(f"**{day_name} {day_date.strftime('%d/%m')}**")

        if not day_events:
            lines.append("Aucun match publié dans les calendriers suivis.")
        else:
            for event in day_events:
                lines.append(
                    f"• **{event['start'].strftime('%H:%M')}** — "
                    f"**{event['game']}** : {event['summary']}"
                )
                competition = (event.get("description") or "").split("\\n", 1)[0].strip()
                if competition:
                    lines.append(f"  Compétition : {competition[:180]}")

        lines.append("")

    if not weekly_events:
        lines.extend([
            "**Aucun match n'est actuellement annoncé cette semaine "
            "dans les calendriers suivis.**",
            "",
        ])

    lines.extend([
        "**Couverture actuelle :** Call of Duty, Counter-Strike 2, "
        "Rocket League, VALORANT et VALORANT Game Changers.",
        "**Horaires :** heure de Paris.",
        "",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ])

    description = "\\n".join(lines)
    # Un identifiant stable par semaine évite les doublons à chaque exécution
    # du workflow ; MEE6 reçoit une seule entrée hebdomadaire.
    guid = hashlib.sha256(
        f"gentle-mates-weekly-calendar-v2:{monday}".encode("utf-8")
    ).hexdigest()

    return {
        "title": f"📅 Gentle Mates — Calendrier du {monday.strftime('%d/%m/%Y')}",
        "link": CALENDAR_FEED_HOME,
        "description": description,
        "published": now_utc,
        "guid": guid,
    }


# ============================================================
# COLLECTE DES ARTICLES
# ============================================================

def collect_category(category):
    collected = {}

    total_searches = (
        len(SEARCHES[category]) * len(LANGUAGES)
    )

    search_number = 0

    for query in SEARCHES[category]:
        for lang, country in LANGUAGES:
            search_number += 1

            print(
                f"[{category}] Recherche "
                f"{search_number}/{total_searches} : "
                f"{query} ({lang})"
            )

            entries = fetch_feed(
                query,
                lang,
                country,
            )

            for entry in entries:
                item = build_item(entry, category)

                if item:
                    collected[item["guid"]] = item

            time.sleep(1.2)

    items = list(collected.values())

    items.sort(
        key=lambda item: item["published"],
        reverse=True,
    )

    return items


# ============================================================
# SAUVEGARDE
# ============================================================

def write_file(filename, content):
    with open(filename, "w", encoding="utf-8") as file:
        file.write(content)


# ============================================================
# PROGRAMME PRINCIPAL
# ============================================================

def main():
    print("====================================")
    print("   GENTLE MATES - GENERATION RSS")
    print("====================================")

    categories = {
        "actualites": (
            "Gentle Mates - Actualités",
            "Actualités et informations Gentle Mates",
        ),
        "matchs": (
            "Gentle Mates - Matchs et résultats",
            "Matchs, calendriers et résultats Gentle Mates",
        ),
        "transferts": (
            "Gentle Mates - Transferts",
            "Transferts, recrutements et changements de roster Gentle Mates",
        ),
    }

    for category, (title, description) in categories.items():
        print(f"\n--- {category.upper()} ---")

        items = collect_category(category)

        rss = create_rss(
            items,
            title,
            description,
        )

        filename = FEED_FILES[category]

        write_file(filename, rss)

        print(
            f"{len(items)} articles enregistrés "
            f"dans {filename}"
        )

    print("\n--- CALENDRIER HEBDOMADAIRE ---")
    try:
        calendar_item = build_weekly_calendar_item()
        calendar_title = "Gentle Mates — Calendrier hebdomadaire"
        calendar_description = (
            "Planning des matchs Gentle Mates du lundi au dimanche, "
            "horaires de Paris."
        )
        calendar_rss = create_rss(
            [calendar_item],
            calendar_title,
            calendar_description,
        )
        write_file(FEED_FILES["calendrier"], calendar_rss)
        print(f"Calendrier hebdomadaire enregistré dans {FEED_FILES['calendrier']}")
    except Exception as error:
        # A calendar-source outage must never block the three existing RSS feeds.
        print(f"AVERTISSEMENT calendrier indisponible : {error}")
        print("Les flux actualités, matchs et transferts restent publiables.")

    print("\n====================================")
    print("   GENERATION TERMINEE")
    print("====================================")


if __name__ == "__main__":
    main()
