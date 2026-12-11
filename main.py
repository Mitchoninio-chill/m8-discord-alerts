
import hashlib
import html
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import feedparser


# ============================================================
# CONFIGURATION
# ============================================================

GOOGLE_NEWS_URL = "https://news.google.com/rss/search"
MAX_ARTICLES_PER_FEED = 30

MAX_AGE_DAYS = {
    "actualites": 30,
    "matchs": 14,
    "transferts": 45,
}

# Pause entre les recherches pour limiter les erreurs HTTP 429.
DELAY_BETWEEN_QUERIES = 1.2
MAX_RETRIES = 3

EXCLUDED_WORDS = [
    "boutique", "shop", "store", "merch", "merchandising",
    "bonnet", "hoodie", "sweat", "t-shirt", "tshirt",
    "casquette", "maillot officiel", "collection",
    "soldes", "promo", "promotion", "vetement",
    "accessoire mode", "original edition",
    "carte cadeau", "gift card", "livraison",
]

BETTING_WORDS = [
    "betting", "betting tips", "prediction", "predictions",
    "prédiction", "prédictions", "pronostic", "pronostics",
    "odds", "paris sportif", "paris sports",
    "prediction market", "wager", "bookmaker",
]

GAME_KEYWORDS = [
    "valorant", "call of duty", "warzone", "black ops",
    "modern warfare", "fortnite", "rocket league",
    "counter-strike", "counter strike", "cs2",
    "teamfight tactics", "tft", "age of empires",
    "fighting games", "rainbow six", "rainbow six siege",
    "r6 siege", "esport", "esports",
]

NEWS_KEYWORDS = [
    "interview", "entretien", "explique", "explains",
    "why", "pourquoi", "chose", "chooses", "choisi",
    "reveals", "revele", "révèle", "annonce",
    "announcement", "partnership", "partenariat",
    "official", "officiel", "actualite", "actualité",
    "news", "esport", "esports", "tournament",
    "tournoi", "competition", "compétition",
    "championship", "championnat",
]

MATCH_KEYWORDS = [
    "match", "matches", "contre", "versus", " vs ",
    "score", "resultat", "résultat", "results",
    "victoire", "défaite", "defaite", "won", "lost",
    "defeats", "beats", "beat", "affronte",
    "affrontera", "face a", "face à",
    "fixture", "fixtures", "schedule", "calendrier",
    "upcoming match",
]

TRANSFER_KEYWORDS = [
    "recrute", "recrutement", "recruited",
    "signing", "signs", "signed", "sign",
    "joins", "joined", "join",
    "rejoint", "rejoignent", "signe chez", "signe avec",
    "quitte", "quittent", "leaves", "left", "departure",
    "depart", "départ", "transfert", "transfer",
    "nouveau capitaine", "nouvelle capitaine",
    "new captain", "captain",
    "nouvel entraîneur", "nouveau coach",
    "new coach", "head coach",
    "roster change", "roster update", "new roster",
    "annonce l'arrivee", "annonce le recrutement",
    "announces roster", "roster announcement",
]

CATEGORIES = {
    "actualites": {
        "title": "M8 - Actualités",
        "file": "feed-actualites.xml",
        "queries": [
            '"Gentle Mates" esports interview OR annonce OR actualité',
            '"Gentle Mates" Valorant OR Rocket League OR Call of Duty',
            '"M8" Gentle Mates esports news',
        ],
    },
    "matchs": {
        "title": "M8 - Matchs et résultats",
        "file": "feed-matchs.xml",
        "queries": [
            '"Gentle Mates" match OR vs OR contre OR calendrier',
            '"Gentle Mates" fixtures OR schedule OR results OR score',
            '"Gentle Mates" Call of Duty OR Valorant OR Rocket League match',
        ],
    },
    "transferts": {
        "title": "M8 - Transferts",
        "file": "feed-transferts.xml",
        "queries": [
            '"Gentle Mates" recrute OR recrutement OR transfert OR signe',
            '"Gentle Mates" joins OR signs OR transfer OR roster',
            '"Gentle Mates" nouveau capitaine OR coach OR quitte OR départ',
        ],
    },
}


# ============================================================
# NETTOYAGE ET NORMALISATION
# ============================================================

def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize(value):
    value = clean_text(value).lower()
    value = unicodedata.normalize("NFKD", value)
    value = "".join(
        char for char in value
        if not unicodedata.combining(char)
    )
    return value


def contains_keyword(text, keywords):
    return any(keyword in text for keyword in keywords)


def mentions_gentle_mates(title):
    return "gentle mates" in title or re.search(r"\bm8\b", title) is not None


# ============================================================
# DATES ET ANCIENNETE DES ARTICLES
# ============================================================

def get_published_date(entry):
    published = entry.get("published_parsed")

    if not published:
        return None

    try:
        return datetime(*published[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def is_recent(article, category):
    published = article.get("published")

    if not published:
        return False

    now = datetime.now(timezone.utc)

    if published > now + timedelta(days=1):
        return False

    max_age = timedelta(days=MAX_AGE_DAYS[category])
    return now - published <= max_age


# ============================================================
# DETECTION DES CATEGORIES
# ============================================================

def is_transfer(title):
    return contains_keyword(title, TRANSFER_KEYWORDS)


def is_match(title):
    if contains_keyword(title, BETTING_WORDS):
        return False

    has_match_word = contains_keyword(title, MATCH_KEYWORDS)

    has_score = bool(
        re.search(r"\b\d{1,2}\s*[-:]\s*\d{1,2}\b", title)
    )

    return has_match_word or has_score


def is_relevant(article, category):
    title = normalize(article["title"])
    summary = normalize(article["summary"])
    combined = title + " " + summary

    # Le nom du club doit être présent dans le titre.
    if not mentions_gentle_mates(title):
        return False

    # Exclusion des articles commerciaux.
    if contains_keyword(combined, EXCLUDED_WORDS):
        return False

    # TRANSFERTS : priorité aux recrutements et changements de roster.
    if category == "transferts":
        return is_transfer(title)

    # MATCHS : exclusion des pronostics et contenus de paris.
    if category == "matchs":
        return is_match(title)

    # ACTUALITES : on évite les doublons des deux autres flux.
    if category == "actualites":
        if is_transfer(title) or is_match(title):
            return False

        has_game = contains_keyword(title, GAME_KEYWORDS)
        has_news_topic = contains_keyword(title, NEWS_KEYWORDS)

        return has_game or has_news_topic

    return False


# ============================================================
# RECHERCHE GOOGLE ACTUALITES
# ============================================================

def fetch_query(query, language):
    params = {
        "q": query,
        "hl": language,
        "gl": "FR",
        "ceid": "FR:fr" if language == "fr" else "US:en",
    }

    url = GOOGLE_NEWS_URL + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 "
                "(compatible; GentleMatesRSS/3.0)"
            )
        },
    )

    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                content = response.read()

            parsed = feedparser.parse(content)

            if parsed.bozo:
                print(f"Avertissement RSS : {query}")

            return parsed.entries

        except urllib.error.HTTPError as error:
            if error.code == 429 or error.code >= 500:
                wait_time = 5 * (attempt + 1)
                print(
                    f"Google News limite la recherche "
                    f"(HTTP {error.code}). Nouvelle tentative "
                    f"dans {wait_time} secondes."
                )
                time.sleep(wait_time)
                continue

            print(f"Erreur HTTP {error.code} : {query}")
            return []

        except Exception as error:
            print(f"Erreur de recherche : {query} - {error}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(3)
            else:
                return []

    print(f"Recherche abandonnée après plusieurs tentatives : {query}")
    return []


# ============================================================
# COLLECTE DES ARTICLES
# ============================================================

def collect_articles(category, config):
    articles = {}

    for language in ["fr", "en"]:
        for query in config["queries"]:
            print(f"Recherche {category} ({language}) : {query}")

            entries = fetch_query(query, language)

            for entry in entries:
                title = clean_text(entry.get("title", ""))
                link = entry.get("link", "")
                summary = clean_text(entry.get("summary", ""))

                if not title or not link:
                    continue

                published_at = get_published_date(entry)

                # Sans date fiable, l'article n'est pas publié.
                if not published_at:
                    continue

                article = {
                    "title": title,
                    "link": link,
                    "summary": summary,
                    "source": clean_text(
                        entry.get("source", {}).get(
                            "title", "Google Actualités"
                        )
                    ),
                    "published": published_at,
                }

                if not is_recent(article, category):
                    continue

                if not is_relevant(article, category):
                    continue

                identifier = hashlib.sha256(
                    link.encode("utf-8")
                ).hexdigest()

                article["id"] = identifier
                articles[identifier] = article

            # Petite pause pour éviter de surcharger Google News.
            time.sleep(DELAY_BETWEEN_QUERIES)

    results = sorted(
        articles.values(),
        key=lambda item: item["published"],
        reverse=True,
    )

    return results[:MAX_ARTICLES_PER_FEED]


# ============================================================
# GENERATION DES FLUX RSS
# ============================================================

def create_feed(config, articles):
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = config["title"]
    ET.SubElement(channel, "link").text = (
        "https://www.gentlemates.fr/esports"
    )
    ET.SubElement(channel, "description").text = (
        "Flux automatique Gentle Mates - "
        "Actualités esport, matchs et transferts."
    )

    for article in articles:
        item = ET.SubElement(channel, "item")

        ET.SubElement(item, "title").text = article["title"]
        ET.SubElement(item, "link").text = article["link"]

        ET.SubElement(
            item, "guid", isPermaLink="false"
        ).text = article["id"]

        description = (
            f"{article['summary']}<br/><br/>"
            f"Source : {article['source']}<br/>"
            f"<a href=\"{html.escape(article['link'], quote=True)}\">"
            f"Lire l'article</a><br/><br/>"
            "Suivi automatique : Gentle Mates"
        )

        ET.SubElement(item, "description").text = description

        ET.SubElement(item, "pubDate").text = format_datetime(
            article["published"]
        )

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")

    with open(config["file"], "wb") as file:
        tree.write(
            file,
            encoding="utf-8",
            xml_declaration=True,
        )

    print(
        f"{config['title']} : "
        f"{len(articles)} articles retenus."
    )


# ============================================================
# EXECUTION
# ============================================================

def main():
    print("====================================")
    print("       GENTLE MATES RSS BOT")
    print("====================================")

    for category, config in CATEGORIES.items():
        print()
        print(f"Traitement : {config['title']}")

        articles = collect_articles(category, config)
        create_feed(config, articles)

    print()
    print("====================================")
    print("Les trois flux RSS ont été générés.")
    print("====================================")


if __name__ == "__main__":
    main()
