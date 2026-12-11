
import hashlib
import html
import re
import unicodedata
import urllib.parse
import urllib.request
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

EXCLUDED_WORDS = [
    "boutique", "shop", "store", "merch", "merchandising",
    "bonnet", "hoodie", "sweat", "t-shirt", "tshirt",
    "casquette", "maillot officiel", "collection",
    "soldes", "promo", "promotion", "vetement",
    "accessoire mode", "original edition",
    "carte cadeau", "gift card", "livraison",
]

GAME_KEYWORDS = [
    "valorant", "call of duty", "warzone", "black ops",
    "modern warfare", "fortnite", "rocket league",
    "counter-strike", "counter strike", "cs2",
    "teamfight tactics", "tft", "age of empires",
    "fighting games", "rainbow six", "rainbow six siege",
    "r6 siege", "esport", "esports",
]

ESPORT_NEWS_KEYWORDS = [
    "annonce", "annonce", "announcement", "announces",
    "equipe", "team", "roster", "joueur", "player",
    "tournoi", "tournament", "competition",
    "championnat", "championship", "major", "minor",
    "finale", "final", "champion", "champions",
    "recrutement", "recrute", "transfert",
    "esport", "esports",
]

MATCH_KEYWORDS = [
    "match", "matches", "contre", "versus",
    "vs", "score", "resultat", "results",
    "victoire", "defaite", "won", "lost",
    "defeats", "beats", "beat",
    "affronte", "face a",
]

TRANSFER_ACTIONS = [
    "rejoint gentle mates",
    "rejoignent gentle mates",
    "joins gentle mates",
    "joined gentle mates",
    "signs with gentle mates",
    "signed with gentle mates",
    "signe chez gentle mates",
    "signe avec gentle mates",
    "quitte gentle mates",
    "quittent gentle mates",
    "leaves gentle mates",
    "left gentle mates",
    "depart de gentle mates",
    "departure from gentle mates",
    "leaves m8",
    "joined m8",
    "rejoint m8",
    "quitte m8",
    "gentle mates recrute",
    "gentle mates annonce l'arrivee",
    "gentle mates annonce le recrutement",
    "gentle mates signs",
    "gentle mates sign",
]

CATEGORIES = {
    "actualites": {
        "title": "M8 - Actualités",
        "file": "feed-actualites.xml",
        "queries": [
            '"Gentle Mates" esport actualité',
            '"Gentle Mates" esports news',
            '"Gentle Mates" annonce équipe',
            '"Gentle Mates" roster announcement',
            '"Gentle Mates" Valorant Rocket League',
            '"Gentle Mates" Call of Duty Fortnite',
            '"Gentle Mates" Counter Strike TFT',
            '"Gentle Mates" Age of Empires',
            '"Gentle Mates" Rainbow Six Siege',
        ],
    },

    "matchs": {
        "title": "M8 - Matchs et résultats",
        "file": "feed-matchs.xml",
        "queries": [
            '"Gentle Mates" match score',
            '"Gentle Mates" vs résultat',
            '"Gentle Mates" vs results',
            '"Gentle Mates" calendrier match',
            '"Gentle Mates" upcoming match',
            '"Gentle Mates" Call of Duty match',
            '"Gentle Mates" Rocket League match',
            '"Gentle Mates" Valorant match',
            '"Gentle Mates" Counter Strike match',
        ],
    },

    "transferts": {
        "title": "M8 - Transferts",
        "file": "feed-transferts.xml",
        "queries": [
            '"Gentle Mates" transfert joueur',
            '"Gentle Mates" recrutement joueur',
            '"Gentle Mates" rejoint quitte',
            '"Gentle Mates" signs player',
            '"Gentle Mates" joins leaves roster',
            '"Gentle Mates" roster change',
            '"Gentle Mates" official signing',
            '"Gentle Mates" departure player',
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


# ============================================================
# VERIFICATION DE LA DATE
# ============================================================

def get_published_date(entry):
    published = entry.get("published_parsed")

    if not published:
        return None

    try:
        return datetime(
            *published[:6],
            tzinfo=timezone.utc
        )
    except (TypeError, ValueError):
        return None


def is_recent(article, category):
    published = article.get("published")

    if not published:
        return False

    now = datetime.now(timezone.utc)

    # Refuse les dates anormalement situées dans le futur.
    if published > now + timedelta(days=1):
        return False

    max_age = timedelta(
        days=MAX_AGE_DAYS[category]
    )

    return now - published <= max_age


# ============================================================
# FILTRAGE DES ARTICLES
# ============================================================

def is_relevant(article, category):
    title = normalize(article["title"])
    summary = normalize(article["summary"])

    combined = title + " " + summary

    # Le nom Gentle Mates doit être dans le titre.
    if "gentle mates" not in title and "m8" not in title:
        return False

    # Exclusion des articles commerciaux.
    if contains_keyword(combined, EXCLUDED_WORDS):
        return False

    # ACTUALITES
    if category == "actualites":

        has_game = contains_keyword(
            title, GAME_KEYWORDS
        )

        has_esport_topic = contains_keyword(
            title, ESPORT_NEWS_KEYWORDS
        )

        return has_game and has_esport_topic

    # MATCHS ET RESULTATS
    if category == "matchs":

        has_match_word = contains_keyword(
            title, MATCH_KEYWORDS
        )

        # Recherche également un score du type 2-1, 3:0 ou 4-2.
        has_score = bool(
            re.search(
                r"\b\d{1,2}\s*[-:]\s*\d{1,2}\b",
                title
            )
        )

        # Un simple tournoi ou une compétition ne suffit plus.
        return has_match_word or has_score

    # TRANSFERTS
    if category == "transferts":

        # Il faut une action claire concernant Gentle Mates.
        # Les articles parlant seulement d'anciens joueurs sont exclus.
        return contains_keyword(
            title, TRANSFER_ACTIONS
        )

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

    url = (
        GOOGLE_NEWS_URL
        + "?"
        + urllib.parse.urlencode(params)
    )

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 "
                "(compatible; GentleMatesRSS/2.0)"
            )
        },
    )

    try:
        with urllib.request.urlopen(
            request, timeout=25
        ) as response:
            content = response.read()

        parsed = feedparser.parse(content)

        if parsed.bozo:
            print(
                f"Avertissement RSS : {query}"
            )

        return parsed.entries

    except Exception as error:
        print(
            f"Erreur de recherche : {query} - {error}"
        )
        return []


# ============================================================
# COLLECTE DES ARTICLES
# ============================================================

def collect_articles(category, config):
    articles = {}

    for language in ["fr", "en"]:

        for query in config["queries"]:

            print(
                f"Recherche {category} "
                f"({language}) : {query}"
            )

            entries = fetch_query(
                query, language
            )

            for entry in entries:

                title = clean_text(
                    entry.get("title", "")
                )

                link = entry.get("link", "")

                summary = clean_text(
                    entry.get("summary", "")
                )

                if not title or not link:
                    continue

                published_at = get_published_date(
                    entry
                )

                # Pas de date fiable = pas de publication.
                if not published_at:
                    continue

                article = {
                    "title": title,
                    "link": link,
                    "summary": summary,
                    "source": clean_text(
                        entry.get("source", {}).get(
                            "title",
                            "Google Actualités"
                        )
                    ),
                    "published": published_at,
                }

                if not is_recent(
                    article, category
                ):
                    continue

                if not is_relevant(
                    article, category
                ):
                    continue

                identifier = hashlib.sha256(
                    link.encode("utf-8")
                ).hexdigest()

                article["id"] = identifier

                articles[identifier] = article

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

    rss = ET.Element(
        "rss", version="2.0"
    )

    channel = ET.SubElement(
        rss, "channel"
    )

    ET.SubElement(
        channel, "title"
    ).text = config["title"]

    ET.SubElement(
        channel, "link"
    ).text = "https://www.gentlemates.fr/esports"

    ET.SubElement(
        channel, "description"
    ).text = (
        "Flux automatique Gentle Mates - "
        "Actualités esport, matchs et transferts."
    )

    for article in articles:

        item = ET.SubElement(
            channel, "item"
        )

        ET.SubElement(
            item, "title"
        ).text = article["title"]

        ET.SubElement(
            item, "link"
        ).text = article["link"]

        ET.SubElement(
            item,
            "guid",
            isPermaLink="false"
        ).text = article["id"]

        description = (
            f"{article['summary']}<br/><br/>"
            f"Source : {article['source']}<br/>"
            f"<a href=\""
            f"{html.escape(article['link'], quote=True)}"
            f"\">Lire l'article</a><br/><br/>"
            "Suivi automatique : Gentle Mates"
        )

        ET.SubElement(
            item, "description"
        ).text = description

        ET.SubElement(
            item, "pubDate"
        ).text = format_datetime(
            article["published"]
        )

    tree = ET.ElementTree(rss)

    ET.indent(
        tree, space="  "
    )

    with open(
        config["file"], "wb"
    ) as file:

        tree.write(
            file,
            encoding="utf-8",
            xml_declaration=True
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
        print(
            f"Traitement : {config['title']}"
        )

        articles = collect_articles(
            category, config
        )

        create_feed(
            config, articles
        )

    print()
    print("====================================")
    print("Les trois flux RSS ont été générés.")
    print("====================================")


if __name__ == "__main__":
    main()
