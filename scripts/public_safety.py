"""Publish reviewed, non-identifying public safety summaries."""
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from urllib.parse import urlsplit, urljoin
import re
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
COUNTIES = {"Bell", "Coryell", "Lampasas"}

def build_public_safety(directory, rss):
    records = json.loads((ROOT / "public_safety.json").read_text())
    items = {}
    now = datetime.now(timezone.utc)
    for row in records:
        if row.get("county") not in COUNTIES or row.get("reviewed") is not True:
            continue
        if row.get("contains_personal_details") is not False:
            continue
        try:
            date = datetime.fromisoformat(row["published"].replace("Z", "+00:00"))
            url = row["source_url"]
            if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
                continue
            if not date.tzinfo or not now-timedelta(days=14) <= date <= now:
                continue
            title = row["county"] + " County | " + row["headline"]
            desc = row["summary"] + " Arrests and allegations are not convictions."
            items[url] = dict(title=title, url=url, summary=desc, date=format_datetime(date), image=None)
        except (KeyError, ValueError, TypeError):
            continue
    # Publish document-level links, not individual booking records.
    bulletin = "https://www.copperascovetx.gov/458/Daily-Bulletin"
    try:
        response = requests.get(bulletin, timeout=12)
        response.raise_for_status()
        for a in BeautifulSoup(response.text, "html.parser").select("a[href]"):
            label = a.get_text(" ", strip=True)
            match = re.fullmatch(r"([A-Za-z]+ \d{1,2}, \d{4})(?:\s*\(PDF\))?", label)
            if not match:
                continue
            try:
                date = datetime.strptime(match.group(1), "%B %d, %Y").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            url = urljoin(bulletin, a["href"])
            if urlsplit(url).hostname != urlsplit(bulletin).hostname or not now-timedelta(days=14) <= date <= now:
                continue
            items[url] = dict(title="Copperas Cove | Police daily bulletin: " + match.group(1), url=url, summary="Official daily police activity bulletin. Information is preliminary and may change. Arrests are not convictions.", date=format_datetime(date), image=None)
    except requests.RequestException as exc:
        print("Public safety bulletin unavailable:", exc)
    entries = sorted(items.values(), key=lambda x: __import__("email.utils", fromlist=["parsedate_to_datetime"]).parsedate_to_datetime(x["date"]), reverse=True)
    name = "Coryell Mugshots Gone Wild"
    slug = "mugshots-gone-wild"
    (directory / (slug + ".xml")).write_text(rss(name, "https://cryptoqueen23.github.io/feedsovereign/", entries), encoding="utf-8")
    return dict(name=name, slug=slug, status="ok" if entries else "no_items", checked=now.isoformat(), count=len(entries), latest=entries[0]["title"] if entries else None, latest_date=entries[0]["date"] if entries else None, summaries=len(entries))
