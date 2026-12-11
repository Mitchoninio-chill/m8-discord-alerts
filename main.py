
import feedparser
import hashlib
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import format_datetime

BASE_URL = "https://news.google.com/rss/search"

CATEGORIES = {
    "actualites": {
        "title": "M8 - Actualités",
        "file": "feed-actualites.xml",
        "queries": [
            '"Gentle Mates" esport actualité',
            '"Gentle Mates" annonce équipe roster',
            'site:gentlemates.com Gentle Mates',
        ],
    },
    "matchs": {
        "title": "M8 - Matchs et résultats",
        "file": "feed-matchs.xml",
        "queries": [
            '"Gentle Mates" match résultat score',
            '"Gentle Mates" calendrier match esport',
            '"Gentle Mates" victoire défaite tournoi',
        ],
    },
    "transferts": {
        "title": "M8 - Transferts",
        "file": "feed-transferts.xml",
        "queries": [
            '"Gentle Mates" transfert joueur',
            '"Gentle Mates" rejoint quitte roster',
            '"Gentle Mates" recrutement départ joueur',
        ],
    },
}


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def fetch_query(query):
    params = urllib.parse.urlencode({
        "q": query,
        "hl": "fr",
        "gl": "FR",
        "ceid": "FR:fr",
    })

    url = f"{BASE_URL}?{params}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; M8DiscordBot/1.0)"}
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            content = response.read()

        return feedparser.parse(content).entries

    except Exception as error:
        print(f"Erreur source ({query}) : {error}")
        return []


def collect_category(config):
    articles = {}

    for query in config["queries"]:
        for entry in fetch_query(query):
            title = clean_text(entry.get("title", ""))
            link = entry.get("link", "")
            summary = clean_text(entry.get("summary", ""))

            if not title or not link:
                continue

            if "Gentle Mates" not in title and "Gentle Mates" not in summary:
                continue

            identifier = hashlib.sha256(
                link.encode("utf-8")
            ).hexdigest()

            published = entry.get("published_parsed")

            if published:
                published_at = datetime(
                    *published[:6], tzinfo=timezone.utc
                )
            else:
                published_at = datetime.now(timezone.utc)

            articles[identifier] = {
                "id": identifier,
                "title": title,
                "link": link,
                "summary": summary,
                "published": published_at,
                "source": entry.get("source", {}).get("title", "Google Actualités"),
            }

    return sorted(
        articles.values(),
        key=lambda article: article["published"],
        reverse=True
    )[:30]


def create_feed(config, articles):
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = config["title"]
    ET.SubElement(channel, "link").text = "https://www.gentlemates.com/"
    ET.SubElement(
        channel, "description"
    ).text = "Actualités de Gentle Mates - Sources presse et esport."

    for article in articles:
        item = ET.SubElement(channel, "item")

        ET.SubElement(item, "title").text = article["title"]
        ET.SubElement(item, "link").text = article["link"]
        ET.SubElement(item, "guid", isPermaLink="false").text = article["id"]

        description = (
            f"{article['summary']}<br/><br/>"
            f"Source : {article['source']}<br/>"
            f"<a href=\"{article['link']}\">Lire l'article</a>"
        )

        ET.SubElement(item, "description").text = description

        ET.SubElement(
            item, "pubDate"
        ).text = format_datetime(article["published"])

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")

    with open(config["file"], "wb") as file:
        tree.write(file, encoding="utf-8", xml_declaration=True)

    print(
        f"{config['title']} : {len(articles)} articles"
    )


def main():
    for config in CATEGORIES.values():
        articles = collect_category(config)
        create_feed(config, articles)

    print("Les trois flux RSS M8 ont été générés.")


if __name__ == "__main__":
    main()
