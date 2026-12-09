"""Read official police news and describe access for booking and blotter sources."""

import calendar
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import re
from zoneinfo import ZoneInfo
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import feedparser
import requests

COPPERAS = "Copperas Cove Police Department"
KILLEEN = "Killeen Police Department"
TEMPLE = "Temple Police Department"
AUSTIN = "Austin Police Department"
ROUND_ROCK = "Round Rock Police Department"
MCLENNAN_SHERIFF = "McLennan County Sheriff's Office"
BURNET_SHERIFF = "Burnet County Sheriff's Office"
MCLENNAN_RSS = "https://www.mclennan.gov/RSSFeed.aspx?ModID=63&CID=Sheriffs-Office-12"
BURNET_RSS = "https://www.burnetcountytexas.org/RSSFeed.aspx?ModID=1&CID=All-newsflash.xml"
HAYS_SHERIFF = "Hays County Sheriff's Office"
ROUND_ROCK_NEWS = "https://www.roundrocktexas.gov/news/?_department=police"
HAYS_RSS = "https://www.hayscountytx.gov/RSSFeed.aspx?ModID=1&CID=Sheriffs-Office-News-8"
AUSTIN_NEWS = "https://www.austintexas.gov/police/news"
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
    ROUND_ROCK: (ROUND_ROCK_NEWS, "public_html"),
    HAYS_SHERIFF: (HAYS_RSS, "public_rss"),
    MCLENNAN_SHERIFF: (MCLENNAN_RSS, "public_rss"),
    BURNET_SHERIFF: (BURNET_RSS, "public_rss"),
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


def read_round_rock(content):
    page = BeautifulSoup(content, "html.parser")
    cards = page.select(".facetwp-template article.department-category-police")
    if not cards:
        raise ValueError("Expected the Round Rock Police newsroom listing")
    for card in cards:
        title = card.select_one(".elementor-post__title a[href]")
        date = card.select_one(".elementor-post-date")
        if title is None or date is None:
            continue
        try:
            published = datetime.strptime(date.get_text(strip=True), "%B %d, %Y")
        except ValueError:
            continue
        yield (
            title.get_text(" ", strip=True), urljoin(ROUND_ROCK_NEWS, title["href"]),
            published.replace(tzinfo=ZoneInfo("America/Chicago")),
        )


def read_burnet_sheriff(content):
    for title, url, published in read_killeen(content):
        if re.search(r"\bBurnet County Sheriff(?:['’]s Office)?\b", title, re.I):
            yield title, url, published


def release_topic(title):
    if re.search(r"\bpolice department\b.*\bdiscontinues use of flock safety technology\b", title, re.I):
        return "Discontinued use of Flock Safety technology"
    if re.search(r"\b(?:custodial death|death in custody)\b", title, re.I):
        return "Death in custody"
    match = CRIME.search(title)
    if not match:
        return None
    label = match[0].lower()
    if label in {"arrest", "arrests", "arrested"}:
        return "reported arrest"
    return "reported charges" if label == "charged" else label


def regional_news(now, report):
    seen = set()
    for agency, source, parse in (
        (KILLEEN, KILLEEN_RSS, read_killeen), (TEMPLE, TEMPLE_NEWS, read_temple),
        (AUSTIN, AUSTIN_NEWS, read_austin_news),
        (ROUND_ROCK, ROUND_ROCK_NEWS, read_round_rock),
        (HAYS_SHERIFF, HAYS_RSS, read_killeen),
        (MCLENNAN_SHERIFF, MCLENNAN_RSS, read_killeen),
        (BURNET_SHERIFF, BURNET_RSS, read_burnet_sheriff),
    ):
        count = 0
        try:
            response = requests.get(source, timeout=12)
            response.raise_for_status()
            host = urlsplit(source).hostname
            if urlsplit(response.url).hostname != host:
                raise ValueError("Unexpected news source host")
            for title, url, date in parse(response.content):
                topic = release_topic(title)
                target = urlsplit(url)
                if (url in seen or topic is None or target.scheme != "https" or target.hostname != host
                        or not now - timedelta(days=14) <= date <= now):
                    continue
                seen.add(url)
                count += 1
                label = topic
                yield dict(
                    title=f"{agency} | {label[0].upper() + label[1:]}", url=url,
                    summary=f"Official {agency} release. Read the source for the reported details.",
                    date=format_datetime(date), image=None, category="Public safety news", agency=agency,
                    published_at=date, publication_topic=label,
                )
            report[agency] = {"status": "ok", "count": count}
        except (requests.RequestException, ValueError) as exc:
            report[agency] = {"status": "unavailable", "count": count}
            print(f"{agency} news unavailable: {type(exc).__name__}")


def retained_news(previous_feed, now, report):
    """Keep recent official news on temporary source failures without changing its ID."""
    from email.utils import parsedate_to_datetime
    from xml.etree import ElementTree as ET

    unavailable = {agency for agency, info in report.items() if info["status"] == "unavailable"}
    if not unavailable or not previous_feed.exists():
        return
    try:
        root = ET.parse(previous_feed)
    except (ET.ParseError, OSError):
        return
    for row in root.findall("./channel/item"):
        title, url = row.findtext("title", ""), row.findtext("link", "")
        agency = title.partition(" | ")[0]
        if agency not in unavailable or row.findtext("category") != "Public safety news":
            continue
        parsed_url = urlsplit(url)
        if parsed_url.scheme != "https" or parsed_url.hostname != urlsplit(SOURCES[agency][0]).hostname:
            continue
        try:
            stamp = parsedate_to_datetime(row.findtext("pubDate"))
        except (TypeError, ValueError):
            continue
        if stamp.tzinfo and now - timedelta(days=14) <= stamp <= now:
            yield dict(title=title, url=url, guid=row.findtext("guid", url),
                       summary=row.findtext("description", ""), category="Public safety news",
                       date=format_datetime(stamp), agency=agency, image=None)
