"""Read official police news and describe access for booking and blotter sources."""

import calendar
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import feedparser
import requests

COPPERAS = "Copperas Cove Police Department"
KILLEEN = "Killeen Police Department"
TEMPLE = "Temple Police Department"
AUSTIN = "Austin Police Department"
NEW_BRAUNFELS = "New Braunfels Police Department"
AUSTIN_NEWS = "https://www.austintexas.gov/police/news"
NEW_BRAUNFELS_RSS = "https://www.newbraunfels.gov/RSSFeed.aspx?ModID=1&CID=Police-Department-Media-Releases-21"
KILLEEN_RSS = "https://killeenpdnews.com/feed/"
TEMPLE_NEWS = "https://www.templetx.gov/newslist.php"
SOURCES = {
    COPPERAS: ("https://www.copperascovetx.gov/458/Daily-Bulletin", "public_pdf"),
    "Coryell County Sheriff's Office": (
        "https://coryellcountysheriff.com/jail-roster/", "provider_authorization_required"
    ),
    "Gatesville Police Department": ("https://www.gatesvilletx.com/police/", "blotter_unavailable"),
    "Bell County Sheriff's Office": (
        "https://www.bellcountytx.com/county_government/sheriff/bell_county_jail.php",
        "booking_inquiry_unavailable",
    ),
    "Lampasas County Sheriff's Office": (
        "https://www.co.lampasas.tx.us/page/lampasas.Sheriff", "no_booking_feed_found"
    ),
    KILLEEN: (KILLEEN_RSS, "public_rss"),
    TEMPLE: (TEMPLE_NEWS, "public_html"),
    AUSTIN: (AUSTIN_NEWS, "public_html"),
    NEW_BRAUNFELS: (NEW_BRAUNFELS_RSS, "public_rss"),
}
CRIME = re.compile(r"\b(arrests?|arrested|charged|shootings?|homicides?|robbery|burglary|investigate[sd]? a death)\b", re.I)


def read_killeen(content):
    parsed = feedparser.parse(content)
    if not parsed.version:
        raise ValueError("Expected a police news feed")
    for entry in parsed.entries:
        if entry.get("published_parsed"):
            date = datetime.fromtimestamp(calendar.timegm(entry.published_parsed), timezone.utc)
            yield entry.get("title", ""), entry.get("link", ""), date


def read_temple(content):
    page = BeautifulSoup(content, "html.parser")
    cards = page.select(".news-list-item .news-info")
    if not cards:
        raise ValueError("Expected city news cards")
    for card in cards:
        title, date = card.select_one(".news-title"), card.select_one(".news-date")
        anchor = title.find_parent("a", href=True) if title else None
        if not anchor or not date:
            continue
        text = title.get_text(" ", strip=True)
        if "temple police" not in text.lower():
            continue
        try:
            published = datetime.strptime(date.get_text(strip=True), "%b %d, %Y")
        except ValueError:
            continue
        yield text, urljoin(TEMPLE_NEWS, anchor["href"]), published.replace(tzinfo=timezone.utc)


def read_austin_news(content):
    page = BeautifulSoup(content, "html.parser")
    cards = page.select(".row-container .views-field-title a[href]")
    if not cards:
        raise ValueError("Expected Austin Police news cards")
    for anchor in cards:
        row = anchor.find_parent(class_="row-container")
        timestamp = row.select_one("time[datetime]") if row else None
        if timestamp:
            yield (
                anchor.get_text(" ", strip=True), urljoin(AUSTIN_NEWS, anchor["href"]),
                datetime.fromisoformat(timestamp["datetime"].replace("Z", "+00:00")),
            )


def regional_news(now, report):
    seen = set()
    for agency, source, parse in (
        (KILLEEN, KILLEEN_RSS, read_killeen), (TEMPLE, TEMPLE_NEWS, read_temple),
        (AUSTIN, AUSTIN_NEWS, read_austin_news),
        (NEW_BRAUNFELS, NEW_BRAUNFELS_RSS, read_killeen),
    ):
        count = 0
        try:
            response = requests.get(source, timeout=12)
            response.raise_for_status()
            host = urlsplit(source).hostname
            if urlsplit(response.url).hostname != host:
                raise ValueError("Unexpected news source host")
            for title, url, date in parse(response.content):
                topic = CRIME.search(title)
                target = urlsplit(url)
                if (url in seen or topic is None or target.scheme != "https" or target.hostname != host
                        or not now - timedelta(days=14) <= date <= now):
                    continue
                seen.add(url)
                count += 1
                label = topic[0].lower()
                if label in {"arrest", "arrests", "arrested"}:
                    label = "reported arrest"
                elif label == "charged":
                    label = "reported charges"
                yield dict(
                    title=f"{agency} | {label.capitalize()}", url=url,
                    summary=f"Official {agency} release. Read the source for the reported details.",
                    date=format_datetime(date), image=None, category="Public safety news",
                )
            report[agency] = {"status": "ok", "count": count}
        except (requests.RequestException, ValueError) as exc:
            report[agency] = {"status": "unavailable", "count": count}
            print(f"{agency} news unavailable: {type(exc).__name__}")
