
import hashlib
import html
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from email.utils import format_datetime

import feedparser


# ============================================================
# CONFIGURATION
# ============================================================

GOOGLE_NEWS_URL = "https://news.google.com/rss/search"

MAX_ARTICLES_PER_FEED = 30

GAME_KEYWORDS = [
    "valorant",
    "call of duty",
    "warzone",
    "black ops",
    "modern warfare",
    "fortnite",
    "rocket league",
    "counter-strike",
    "counter strike",
    "cs2",
    "tft",
    "teamfight tactics",
    "age of empires",
    "fighting game",
    "esport",
    "esports",
    "gaming",
]

EXCLUDED_WORDS = [
    "boutique",
    "shop",
    "store",
    "merch",
    "merchandising",
    "bonnet",
    "hoodie",
    "sweat",
    "t-shirt",
    "tshirt",
    "casquette",
    "maillot officiel",
    "collection",
    "soldes",
    "promo",
    "promotion",
    "vêtement",
    "vetement",
    "accessoire mode",
]

CATEGORIES = {
    "actualites": {
        "title": "M8 - Actualités",
        "file": "feed-actualites.xml",
        "queries": [
            '"Gentle Mates" esport actualité équipe',
            '"Gentle Mates" esports news team',
            '"Gentle Mates" annonce compétition tournoi',
            '"Gentle Mates" roster équipe esport',
            '"Gentle Mates" site:gentlemates.com',
        ],
        "keywords": [
            "esport", "esports", "équipe", "equipe", "team",
            "annonce", "announcement", "tournoi", "tournament",
            "compétition", "competition", "championnat",
            "championship", "roster", "joueur", "player",
            "valorant", "fortnite", "rocket league",
            "call of duty", "warzone", "counter-strike",
            "counter strike", "cs2", "tft",
            "age of empires", "gaming",
        ],
    },

    "matchs": {
        "title": "M8 - Matchs et résultats",
        "file": "feed-matchs.xml",
        "queries": [
            '"Gentle Mates" match résultat score',
            '"Gentle Mates" matches results scores',
            '"Gentle Mates" calendrier matchs esport',
            '"Gentle Mates" schedule fixtures esports',
            '"Gentle Mates" victoire défaite tournoi',
            '"Gentle Mates" vs esport',
        ],
        "keywords": [
            "match", "matches", "résultat", "resultat",
            "results", "score", "scores", "victoire",
            "défaite", "defaite", "win", "loss",
            "won", "lost", "schedule", "fixture",
            "calendrier", "affronte", "against",
            "versus", "vs.", "vs ",
            "playoffs", "play-off", "finale",
            "tournament", "tournoi",
        ],
    },

    "transferts": {
        "title": "M8 - Transferts",
        "file": "feed-transferts.xml",
        "queries": [
            '"Gentle Mates" transfert joueur',
            '"Gentle Mates" recrutement départ roster',
            '"Gentle Mates" rejoint quitte équipe',
            '"Gentle Mates" transfer joins leaves roster',
            '"Gentle Mates" signs player',
            '"Gentle Mates" departure signing',
        ],
        "keywords": [
            "transfert", "transfer", "transfers",
            "recrutement", "recrute", "recruited",
            "signing", "signed", "signs",
            "rejoint", "joins", "joined",
            "quitte", "leaves", "left",
            "départ", "depart", "departure",
            "arrivée", "arrivee", "arrival",
            "roster change", "roster move",
            "free agent", "libre",
            "prêt", "pret", "loan",
            "benched", "remplacé", "remplace",
            "released", "release",
        ],
    },
}


# ============================================================
# OUTILS
# ============================================================

def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]*>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize(value):
    return clean_text(value).lower()


def is_relevant(article, category):
    title = normalize(article["title"])
    summary = normalize(article["summary"])

    combined = title + " " + summary

    # L'article doit réellement parler de Gentle Mates.
    if "gentle mates" not in combined:
        return False

    # Exclusion des articles commerciaux et de la boutique.
    if any(word in combined for word in EXCLUDED_WORDS):
        return False

    # Les articles doivent concerner l'esport.
    if category == "actualites":
        return any(
            word in combined for word in GAME_KEYWORDS
        ) and any(
            word in combined
            for word in CATEGORIES[category]["keywords"]
        )

    # Pour les matchs, on exige un vocabulaire de rencontre.
    if category == "matchs":
        return any(
            word in combined
            for word in CATEGORIES[category]["keywords"]
        )

    # Pour les transferts, on exige un vocabulaire de mouvement.
    if category == "transferts":
        return any(
            word in combined
            for word in CATEGORIES[category]["keywords"]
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

    url = GOOGLE_NEWS_URL + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; GentleMatesRSS/1.0)"
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            content = response.read()

        parsed = feedparser.parse(content)

        if parsed.bozo:
            print(f"Avertissement de lecture RSS : {query}")

        return parsed.entries

    except Exception as error:
        print(f"Erreur de recherche : {query} - {error}")
        return []


# ============================================================
# COLLECTE DES ARTICLES
# ============================================================

def collect_articles(category, config):
    articles = {}

    for language in ["fr", "en"]:
        for query in config["queries"]:

            print(
                f"Recherche {category} ({language}) : {query}"
            )

            entries = fetch_query(query, language)

            for entry in entries:
                title = clean_text(entry.get("title", ""))
                link = entry.get("link", "")
                summary = clean_text(entry.get("summary", ""))

                if not title or not link:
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
                }

                if not is_relevant(article, category):
                    continue

                identifier = hashlib.sha256(
                    link.encode("utf-8")
                ).hexdigest()

                published = entry.get("published_parsed")

                if published:
                    try:
                        published_at = datetime(
                            *published[:6],
                            tzinfo=timezone.utc
                        )
                    except (TypeError, ValueError):
                        published_at = datetime.now(timezone.utc)
                else:
                    published_at = datetime.now(timezone.utc)

                article["id"] = identifier
                article["published"] = published_at

                articles[identifier] = article

    results = sorted(
        articles.values(),
        key=lambda item: item["published"],
        reverse=True,
    )

    return results[:MAX_ARTICLES_PER_FEED]


# ============================================================
# GENERATION RSS
# ============================================================

def create_feed(config, articles):
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = config["title"]

    ET.SubElement(
        channel, "link"
    ).text = "https://www.gentlemates.com/"

    ET.SubElement(
        channel, "description"
    ).text = (
        "Flux automatique Gentle Mates - "
        "Actualités esport, matchs et transferts."
    )

    for article in articles:
        item = ET.SubElement(channel, "item")

        ET.SubElement(item, "title").text = article["title"]

        ET.SubElement(item, "link").text = article["link"]

        ET.SubElement(
            item,
            "guid",
            isPermaLink="false"
        ).text = article["id"]

        description = (
            f"{article['summary']}<br/><br/>"
            f"Source : {article['source']}<br/>"
            f"<a href=\"{html.escape(article['link'], quote=True)}\">"
            "Lire l'article</a><br/><br/>"
            "Suivi automatique : Gentle Mates"
        )

        ET.SubElement(
            item, "description"
        ).text = description

        ET.SubElement(
            item, "pubDate"
        ).text = format_datetime(article["published"])

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")

    with open(config["file"], "wb") as file:
        tree.write(
            file,
            encoding="utf-8",
            xml_declaration=True
        )

    print(
        f"{config['title']} : {len(articles)} articles retenus."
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
