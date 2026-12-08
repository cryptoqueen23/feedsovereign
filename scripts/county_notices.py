"""Read public safety notices from the official Bell and Lampasas county sites."""

import re
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup
import requests

BELL = "https://www.bellcountytx.com/departments/fire_marshal/burn_ban_status.php"
LAMPASAS = "https://www.co.lampasas.tx.us/page/lampasas.Emergency"


def bell_notice(page):
    article = BeautifulSoup(page, "html.parser").select_one("#page article")
    if article is None:
        return None
    heading = article.select_one(".post-title-wrap h2")
    if heading is None:
        return None
    match = re.fullmatch(
        r"Burn Ban Status\s*\((LIFTED|IN EFFECT)\)",
        heading.get_text(" ", strip=True),
        re.IGNORECASE,
    )
    if match is None:
        return None
    status = match[1].lower()
    guid = f"{BELL}#{status.replace(' ', '-')}"
    detail = ""
    for paragraph in article.select("p"):
        order_date = re.match(
            r"([A-Z][a-z]+ \d{1,2}, \d{4})\s+\(Bell County, Texas\)",
            paragraph.get_text(" ", strip=True),
        )
        if order_date:
            guid += f"-{quote(order_date[1])}"
            detail = f" The county order is dated {order_date[1]}."
            break
    return dict(
        title=f"Bell County | Burn ban {status}",
        url=BELL,
        guid=guid,
        summary=f"The Bell County Fire Marshal lists the county burn ban as {status}.{detail} "
                "Check the official page for the current order and any restrictions.",
    )


def lampasas_notice(page):
    soup = BeautifulSoup(page, "html.parser")
    label = "Extreme Wildfire Danger"
    for anchor in soup.select(".story a[href]"):
        if anchor.get_text(" ", strip=True) != label:
            continue
        url = quote(urljoin(LAMPASAS, anchor["href"]), safe=":/%?&=+")
        target = urlsplit(url)
        if (target.scheme != "https" or target.netloc != urlsplit(LAMPASAS).netloc
                or not target.path.startswith("/upload/") or not target.path.lower().endswith(".pdf")):
            continue
        return dict(
            title="Lampasas County | Extreme wildfire danger guidance",
            url=url,
            summary="Lampasas County Emergency Management links to this public service "
                    "announcement on wildfire precautions.",
        )
    return None


def read_county_notices():
    for county, url, parse in (
        ("Bell", BELL, bell_notice),
        ("Lampasas", LAMPASAS, lampasas_notice),
    ):
        try:
            response = requests.get(url, timeout=12)
            response.raise_for_status()
            if urlsplit(response.url).hostname != urlsplit(url).hostname:
                print(f"{county} County notice redirected off the official site")
                continue
            notice = parse(response.text)
        except requests.RequestException as exc:
            print(f"{county} County notice unavailable: {exc}")
            continue
        if notice is None:
            print(f"{county} County notice could not be verified")
            continue
        yield notice


def build_county_alerts(directory, rss):
    from datetime import datetime, timezone

    items = list(read_county_notices())
    name, slug = "Central Texas Public Safety Alerts", "central-texas-public-safety-alerts"
    home = "https://cryptoqueen23.github.io/feedsovereign/"
    (directory / (slug + ".xml")).write_text(rss(name, home, items), encoding="utf-8")
    return dict(
        name=name, slug=slug, status="ok" if items else "no_items",
        checked=datetime.now(timezone.utc).isoformat(), count=len(items),
        latest=items[0]["title"] if items else None, latest_date=None, summaries=len(items),
    )
