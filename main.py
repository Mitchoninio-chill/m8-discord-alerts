
import hashlib
import re
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import feedparser


# ============================================================
# CONFIGURATION
# ============================================================

FEED_ACTUALITES = "feed-actualites.xml"
FEED_MATCHS = "feed-matchs.xml"
FEED_TRANSFERTS = "feed-transferts.xml"

MAX_AGE = {
    "actualites": 30,
    "matchs": 14,
    "transferts": 45,
}

GOOGLE_NEWS_URL = (
    "https://news.google.com/rss/search?q={query}"
    "&hl={lang}&gl={country}&ceid={country}:{lang}"
)

# Recherches en français et en anglais.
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
    "cod",
    "fortnite",
    "rocket league",
    "rainbow six",
    "rainbow six siege",
    "r6",
    "league of legends",
    "lol",
    "tft",
    "teamfight tactics",
    "age of empires",
    "apex legends",
    "overwatch",
    "fifa",
    "ea sports fc",
    "trackmania",
    "super smash",
]

TRANSFER_KEYWORDS = [
    "transfert",
    "transfers",
    "transfer",
    "transferred",
    "sign",
    "signed",
    "signing",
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
    "roster reveal",
    "roster announcement",
    "reveals roster",
    "announces roster",
    "devoile ses rosters",
    "devoile son roster",
    "roster 2027",
]

MATCH_KEYWORDS = [
    "match",
    "matches",
    "vs",
    "versus",
    "contre",
    "resultat",
    "resultats",
    "score",
    "live score",
    "fixtures",
    "schedule",
    "calendar",
    "calendrier",
    "victoire",
    "defaite",
    "win",
    "loss",
    "playoffs",
    "finale",
    "demi-finale",
    "quarterfinal",
    "semifinal",
    "grand final",
    "qualifiers",
    "phase",
    "week",
    "journee",
]

NEWS_KEYWORDS = [
    "actualite",
    "actualites",
    "interview",
    "explique",
    "annonce",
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
]

# Articles clairement rétrospectifs.
RETROSPECTIVE_PHRASES = [
    "quand boaster annoncait",
    "annoncait son transfert",
    "retour sur",
    "avait rejoint",
    "avait signe",
    "ancien transfert",
]


# ============================================================
# OUTILS TEXTE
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
    """
    Recherche des mots entiers pour éviter les faux positifs.
    Exemple : 'sign' ne doit pas correspondre à 'designe'.
    """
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


def is_betting(title):
    return contains_keyword(title, BETTING_KEYWORDS)


# ============================================================
# CLASSIFICATION
# ============================================================

def is_transfer(title):
    title = normalize(title)

    # Écarter les titres rétrospectifs.
    for phrase in RETROSPECTIVE_PHRASES:
        if phrase in title:
            return False

    return contains_keyword(title, TRANSFER_KEYWORDS)


def is_match(title):
    title = normalize(title)

    # Exclure les anciennes saisons de 2000 à 2025.
    if re.search(r"\b20(?:0\d|1\d|2[0-5])\b", title):
        return False

    if is_betting(title):
        return False

    return contains_keyword(title, MATCH_KEYWORDS)


def is_relevant(title, category):
    title = normalize(title)

    if not mentions_gentle_mates(title):
        return False

    if is_betting(title):
        return False

    # Les transferts sont prioritaires.
    if category == "transferts":
        return is_transfer(title)

    # Les matchs sont prioritaires dans leur flux.
    if category == "matchs":
        return is_match(title)

    # Pour les actualités, éviter les transferts et matchs.
    if category == "actualites":
        if is_transfer(title) or is_match(title):
            return False

        return (
            contains_keyword(title, NEWS_KEYWORDS)
            or contains_keyword(title, GAME_KEYWORDS)
        )

    return False


# ============================================================
# DATE ET RECUPERATION DES ARTICLES
# ============================================================

def get_entry_date(entry):
    parsed = entry.get("published_parsed")

    if not parsed:
        parsed = entry.get("updated_parsed")

    if not parsed:
        return None

    return datetime.fromtimestamp(
        time.mktime(parsed),
        tz=timezone.utc
    )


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
                    f"Erreur HTTP {status}, "
                    f"nouvel essai dans {wait}s"
                )
                time.sleep(wait)
                continue

            return feed.entries

        except Exception as error:
            print(f"Erreur récupération RSS : {error}")
            time.sleep(2 * (attempt + 1))

    return []


# ============================================================
# CREATION DES ARTICLES RSS
# ============================================================

def make_guid(url):
    return hashlib.sha256(
        url.encode("utf-8")
    ).hexdigest()


def build_item(entry, category):
    title = entry.get("title", "").strip()
    url = entry.get("link", "").strip()

    if not title or not url:
        return None

    published = get_entry_date(entry)

    if not published:
        return None

    max_age = MAX_AGE[category]
    limit = datetime.now(timezone.utc) - timedelta(days=max_age)

    if published < limit:
        return None

    if not is_relevant(title, category):
        return None

    description = entry.get("summary", "")
    description = re.sub(
        r"<[^>]+>",
        " ",
        description
    ).strip()

    guid = make_guid(url)

    return {
        "title": title,
        "link": url,
        "description": description,
        "published": published,
        "guid": guid,
    }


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
            f"<pubDate>{format_datetime(item['published'])}</pubDate>",
            "</item>",
        ])

    rss.extend([
        "</channel>",
        "</rss>",
    ])

    return "\n".join(rss)


def xml_escape(value):
    value = str(value)

    return (
        value
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


# ============================================================
# GENERATION DES TROIS FLUX
# ============================================================

def collect_category(category):
    collected = {}
    total_searches = 0

    for query in SEARCHES[category]:
        for lang, country in LANGUAGES:
            total_searches += 1

            print(
                f"[{category}] Recherche "
                f"{total_searches}/"
                f"{len(SEARCHES[category]) * len(LANGUAGES)} : "
                f"{query} ({lang})"
            )

            entries = fetch_feed(
                query,
                lang,
                country,
            )

            for entry in entries:
                item = build_item(entry, category)

                if not item:
                    continue

                # Éviter les doublons.
                collected[item["guid"]] = item

            # Pause pour limiter les erreurs Google News.
            time.sleep(1.2)

    items = list(collected.values())

    # Les plus récents en premier.
    items.sort(
        key=lambda item: item["published"],
        reverse=True,
    )

    return items


def write_file(filename, content):
    with open(filename, "w", encoding="utf-8") as file:
        file.write(content)


def main():
    print("====================================")
    print("   GENTLE MATES - GENERATION RSS")
    print("====================================")

    categories = {
        "actualites": (
            FEED_ACTUALITES,
            "Gentle Mates - Actualités",
            "Actualités et informations Gentle Mates",
        ),
        "matchs": (
            FEED_MATCHS,
            "Gentle Mates - Matchs et résultats",
            "Matchs, calendriers et résultats Gentle Mates",
        ),
        "transferts": (
            FEED_TRANSFERTS,
            "Gentle Mates - Transferts",
            "Transferts, recrutements et changements de roster Gentle Mates",
        ),
    }

    for category, (filename, title, description) in categories.items():
        print(f"\n--- {category.upper()} ---")

        items = collect_category(category)

        rss = create_rss(
            items,
            title,
            description,
        )

        write_file(filename, rss)

        print(
            f"{len(items)} articles enregistrés "
            f"dans {filename}"
        )

    print("\n====================================")
    print("   GENERATION TERMINEE")
    print("====================================")


if __name__ == "__main__":
    main()
