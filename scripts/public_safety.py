"""Publish reviewed, non-identifying public safety summaries."""
import json
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime, parsedate_to_datetime
from urllib.parse import urlsplit, urljoin
import re
import html
import hashlib
from io import BytesIO
from pypdf import PdfReader
from concurrent.futures import ThreadPoolExecutor
import requests
from bs4 import BeautifulSoup

from county_notices import read_county_notices

ROOT = Path(__file__).resolve().parents[1]
COUNTIES = {"Bell", "Coryell", "Lampasas"}


def explicit_adult_arrest(body):
    # Require an explicit arrestee field and an age in the same field.
    # Do not infer identity from nearby names or unrelated ages.
    match = re.search(r"(?im)^\s*(?:ARRESTED PERSON|ARRESTEE|PERSON ARRESTED)\s*:\s*([A-Z][A-Z .,'-]{2,90}?)\s*(?:[,;]\s*|\s+)AGE\s*:\s*(\d{2,3})\b", body)
    if not match or not 18 <= int(match.group(2)) <= 120:
        return None
    if re.search(r"\b(?:NOT ARRESTED|NO ARREST|JUVENILE|VICTIM|WITNESS)\b", body, re.I):
        return None
    return match.group(1).strip(" ,;").title()



def bulletin_arrest(body):
    # Actual bulletin syntax: ARRESTED: SURNAME, GIVEN NAMES: charge.
    if re.search(r"\b(?:JUVENILE|MINOR|CHILD|NOT ARRESTED|NO ARREST)\b", body, re.I):
        return None
    m = re.search(r"\bARRESTED:\s*([A-Z][A-Z .'-]+),\s*([A-Z][A-Z .'-]+):", body, re.I)
    if not m:
        return None
    return (m.group(2).strip() + " " + m.group(1).strip()).title()


def parse_incidents(raw, url, date):
    # Only explicitly labeled adult arrestees may be named.
    rows = re.split(r"(?m)^\s*\d{4}\s+(\d{2}-\d+)\s+", raw)
    result = []
    categories = [
        (r"\bDRIVING WHILE INTOXICATED\b", "Driving while intoxicated"),
        (r"\bHARASSMENT\b", "Harassment"),
        (r"\bTHEFT\b", "Theft"),
        (r"\bASSAULT\b", "Assault"),
        (r"\bCOLLISION\b", "Traffic collision"),
        (r"\bCRIMINAL MISCHIEF\b", "Criminal mischief"),
        (r"\bFRAUDULENT USE\b", "Reported identity-related fraud"),
        (r"\bVIOLATE PROTECTIVE ORDER\b", "Reported protective order violation"),
        (r"\bRECKLESS DAMAGE\b", "Property damage"),
    ]
    for i in range(1, len(rows)-1, 2):
        report, body = rows[i], rows[i+1].upper()
        if re.search(r"JUVENILE|RUNAWAY|MINOR|CHILD|SEXUAL", body):
            continue
        category = next((label for pattern, label in categories if re.search(pattern, body)), None)
        if not category:
            continue
        # Distinguish explicit arrest wording from ordinary incident reports.
        arrest_reported = bool(re.search(r"\b(?:ARRESTED|ARREST OF|WAS TAKEN INTO CUSTODY)\b", body))
        # Never infer a person's role from name recognition alone.
        title = "Copperas Cove | " + (category if category.startswith("Reported ") else category + " report")
        if arrest_reported:
            title = "Copperas Cove | Arrest reported: " + re.sub(r"^reported ", "", category.lower())
        arrested_name = explicit_adult_arrest(rows[i+1]) if arrest_reported else None
        candidate = bulletin_arrest(rows[i+1]) if arrest_reported else None
        if candidate and not arrested_name:
            print('Named arrest detected; adult status requires review:', report)
        if arrested_name:
            title = "Copperas Cove | Arrest reported: " + arrested_name + " — " + category.lower()
        guid = url + "#report-" + report
        result.append(dict(title=title, url=url, guid=guid, summary=(("Officially reported adult arrestee: " + arrested_name + ". ") if arrested_name else "") + "Copperas Cove Police Department reported " + re.sub(r"^reported ", "", category.lower()) + " in its " + date.strftime("%B %d, %Y") + " daily bulletin (report " + report + "). Reports and allegations do not establish guilt.", date=format_datetime(date), image=None, arrest_reported=arrest_reported, arrested_name=arrested_name, name_review_required=bool(candidate and not arrested_name)))
    return result

def read_bulletin(item):
    try:
        response = requests.get(item["url"], timeout=10)
        response.raise_for_status()
        if len(response.content) > 4_000_000 or not response.content.startswith(b"%PDF"):
            return []
        reader = PdfReader(BytesIO(response.content))
        if len(reader.pages) > 10:
            return []
        raw = "\n".join(page.extract_text() or "" for page in reader.pages)
        return parse_incidents(raw, item["url"], parsedate_to_datetime(item["date"]))
    except Exception as exc:
        print("Bulletin parsing failed:", type(exc).__name__)
        return []

def build_public_safety(directory, rss):
    records = json.loads((ROOT / "public_safety.json").read_text())
    items = {}
    now = datetime.now(timezone.utc)
    for row in records:
        if row.get("county") not in COUNTIES or row.get("reviewed") is not True:
            continue
        named_arrest = (row.get("record_type") == "arrest" and row.get("adult_verified") is True and row.get("name_verified") is True and isinstance(row.get("arrested_name"), str) and bool(row["arrested_name"].strip()))
        if row.get("contains_personal_details") is not False and not named_arrest:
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
            if named_arrest:
                desc = "Officially reported arrest: " + row["arrested_name"].strip() + ". " + desc
            items[url] = dict(title=title, url=url, summary=desc, date=format_datetime(date), image=None, reviewed_arrest=named_arrest, agency=row.get("agency", "Official public safety record"))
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
    documents = [item for item in items.values() if "Police daily bulletin:" in item["title"]]
    documents.sort(key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch in pool.map(read_bulletin, documents[:3]):
            for item in batch:
                items[item["guid"]] = item
    entries = sorted(items.values(), key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    # These official notices link directly to the county and may have no publication date.
    entries.extend(read_county_notices())
    # Keep existing overview pages accessible, but exclude them from the publishing feed.
    pages = directory.parent / "incidents"
    pages.mkdir(parents=True, exist_ok=True)
    base = "https://cryptoqueen23.github.io/feedsovereign/incidents/"
    for item in entries:
        if "Police daily bulletin:" not in item["title"] and "#report-" not in item.get("guid", "") and not item.get("reviewed_arrest"):
            continue
        key = hashlib.sha256(item.get("guid", item["url"]).encode()).hexdigest()[:24]
        filename = key + ".html"
        agency = html.escape(item.get("agency", "Copperas Cove Police Department"))
        location = html.escape(item["title"].split(" | ")[0])
        title = html.escape(item["title"])
        description = html.escape(item["summary"])
        if item.get("name_review_required"):
            description += " The bulletin identifies an arrestee; age verification is pending."
        if item.get("arrest_reported") and not item.get("arrested_name"):
            description += " The record includes explicit arrest wording; the person and charge relationship require verification."
        if "Police daily bulletin:" in item["title"]:
            item["summary"] = "Daily police activity overview. Individual incident summaries are available in this feed. Reports and allegations do not establish guilt."
            description = html.escape(item["summary"])
        display_date = parsedate_to_datetime(item["date"]).strftime("%B %d, %Y")
        page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} | Central Texas Mugshots Gone Wild</title><meta property="og:title" content="{title}"><meta property="og:description" content="{description}"><meta property="og:site_name" content="Central Texas Mugshots Gone Wild"><style>
        *{{box-sizing:border-box}}body{{margin:0;background:#f4f5f7;color:#18212c;font:17px/1.65 system-ui,sans-serif}}header{{background:#172332;color:white;padding:24px max(20px,calc((100% - 760px)/2));border-bottom:5px solid #d79b43}}header strong{{font-size:clamp(20px,4vw,30px);line-height:1.2;display:block}}header small{{color:#e3e7ed}}main{{max-width:800px;margin:28px auto;padding:0 18px}}article{{background:white;border:1px solid #dce0e5;border-radius:12px;padding:clamp(20px,5vw,44px)}}h1{{font-size:clamp(28px,5vw,44px);line-height:1.15;margin:12px 0 20px}}.kicker{{font-size:13px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#82500b}}.meta{{color:#4b5563;font-size:14px}}aside{{border-top:1px solid #dce0e5;margin-top:28px;padding-top:18px;font-size:14px;color:#4b5563}}footer{{max-width:760px;margin:24px auto;padding:0 20px;font-size:13px;color:#4b5563}}@media(prefers-color-scheme:dark){{body{{background:#101720;color:#edf1f5}}article{{background:#1b2532;border-color:#394655}}.meta,aside,footer{{color:#c0cbd7}}.kicker{{color:#f2bd70}}}}
        </style></head><body><header><strong>Central Texas Mugshots Gone Wild</strong><small>Local public safety reporting</small></header><main><article><div class="kicker">Police activity</div><h1>{title}</h1><p class="meta">Bulletin date: {display_date} · {location}, Texas</p><p>{description}</p><aside><strong>Source:</strong> {agency}.<p>Preliminary police reports are not findings of guilt. Details may change as investigations proceed.</p></aside></article></main><footer>Central Texas Mugshots Gone Wild · Public safety news</footer></body></html>"""

        (pages / filename).write_text(page, encoding="utf-8")
        item["url"] = base + filename
        item["guid"] = item["url"]
    entries = [item for item in entries if "Police daily bulletin:" not in item["title"]]
    name = "Central Texas Mugshots Gone Wild"
    slug = "mugshots-gone-wild"
    (directory / (slug + ".xml")).write_text(rss(name, "https://cryptoqueen23.github.io/feedsovereign/incidents/", entries), encoding="utf-8")
    return dict(name=name, slug=slug, status="ok" if entries else "no_items", checked=now.isoformat(), count=len(entries), latest=entries[0]["title"] if entries else None, latest_date=entries[0].get("date") if entries else None, summaries=len(entries))
