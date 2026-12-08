"""Publish public safety summaries with verified arrest details."""
import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from functools import partial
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

from booking_photos import image_markup, photo_reference, prepare_photos, retire_photos
from booking_verification import booking_index, normalized_name, verified_booking
from release_arrests import official_release_arrests
from regional_sources import COPPERAS, SOURCES, regional_news

ROOT = Path(__file__).resolve().parents[1]
ROOT_ASSETS = ROOT / "assets"
COUNTIES = {"Bell", "Coryell", "Lampasas", "Travis"}
VERIFY_NOTES = (
    " The bulletin identifies an arrestee; age verification is pending.",
    " The record includes explicit arrest wording; the person and charge relationship require verification.",
)


def explicit_adult_arrest(body):
    # Require an explicit arrestee field and an age in the same field.
    # Do not infer identity from nearby names or unrelated ages.
    matches = list(re.finditer(r"(?im)^\s*(?:ARRESTED PERSON|ARRESTEE|PERSON ARRESTED)\s*:\s*([A-Z][A-Z .,'-]{2,90}?)\s*(?:[,;]\s*|\s+)AGE\s*:\s*(\d{2,3})\b", body))
    if len(matches) != 1 or not 18 <= int(matches[0].group(2)) <= 120:
        return None
    if re.search(r"\b(?:NOT ARRESTED|NO ARREST|JUVENILE|VICTIM|WITNESS)\b", body, re.I):
        return None
    return matches[0].group(1).strip(" ,;").title()



def bulletin_arrests(body):
    # Actual bulletin syntax: ARRESTED: SURNAME, GIVEN NAMES: charge.
    if re.search(r"\b(?:JUVENILE|MINOR|CHILD|NOT ARRESTED|NO ARREST)\b", body, re.I):
        return
    for match in re.finditer(
        r"\bARRESTED:[ \t]*([A-Z][A-Z .'-]+),[ \t]*([A-Z][A-Z .'-]+):[ \t]*([^\n]*)",
        body, re.I,
    ):
        surname, given, charge = match.groups()
        yield {"name": f"{given.strip()} {surname.strip()}".title(), "charge_line": charge.strip()}


def parse_incidents(raw, url, date, bookings=None, editorial=None):
    bookings = bookings or {}
    # Only explicitly labeled adult arrestees may be named.
    rows = re.split(r"(?m)^[ \t]*(\d{4})[ \t]+(\d{2}-\d+)\s+", raw)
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
    for i in range(1, len(rows)-2, 3):
        listed_time, report, original = rows[i:i+3]
        body = original.upper()
        if re.search(r"JUVENILE|RUNAWAY|MINOR|CHILD|SEXUAL", body):
            continue
        category = next((label for pattern, label in categories if re.search(pattern, body)), None)
        # Distinguish explicit arrest wording from ordinary incident reports.
        arrest_reported = (
            bool(re.search(r"\b(?:ARRESTED|ARREST OF|WAS TAKEN INTO CUSTODY)\b", body))
            and not re.search(r"\b(?:NOT ARRESTED|NO ARREST)\b", body)
        )
        if not category and not arrest_reported:
            continue
        category = category or "Police activity"
        # Never infer a person's role from name recognition alone.
        title = "Copperas Cove | " + (category if category.startswith("Reported ") else category + " report")
        if arrest_reported:
            title = "Copperas Cove | Arrest reported: " + re.sub(r"^reported ", "", category.lower())
        arrested_name = explicit_adult_arrest(original) if arrest_reported else None
        candidates = list(bulletin_arrests(original)) if arrest_reported else []
        candidate = candidates[0]["name"] if len(candidates) == 1 else None
        if len(candidates) > 1:
            arrested_name = None
        evidence = bookings.get((url, report), [])
        booking = verified_booking(evidence, candidate or arrested_name)
        if booking:
            arrested_name = " ".join(booking["arrested_name"].split())
        elif evidence:
            arrested_name = None
        photo = photo_reference(booking)
        details = booking_details(booking, report)
        if not any(label == "City" for label, _ in details):
            details.append(("City", "Copperas Cove"))
        if arrested_name:
            # The bulletin category is an incident classification, not a verified booking charge.
            title = "Copperas Cove | Arrest reported: " + arrested_name
        if editorial is not None and arrest_reported:
            editorial.append(dict(
                agency=COPPERAS, bulletin_url=url, report_number=report,
                bulletin_date=date.date().isoformat(), listed_time=listed_time,
                candidates=candidates, verified=bool(arrested_name), photo=bool(photo),
                duplicate=len(evidence) > 1 or len(candidates) > 1,
                article_id=hashlib.sha256(f"{url}#report-{report}".encode()).hexdigest()[:24],
            ))
        facts = dict(details)
        verified = bool(arrested_name and facts.get("Arrest date and time") and facts.get("Reported charges"))
        description = (
            "Copperas Cove Police Department reported "
            + re.sub(r"^reported ", "", category.lower())
            + f" in its {date:%B %d, %Y} daily bulletin (report {report}). "
            + "A person charged with a crime is presumed innocent unless proven guilty."
        )
        if arrested_name:
            description = f"Officially reported adult arrestee: {arrested_name}. " + description
        if booking:
            details_by_label = dict(details)
            statements = [
                f"{label}: {details_by_label[label]}."
                for label in ("Reported charges", "Arrest date and time", "Arresting agency", "Case disposition")
                if label in details_by_label
            ]
            if statements:
                description = " ".join([*statements, description])
        result.append(dict(
            title=title, url=url, guid=url + "#report-" + report,
            summary=description, date=format_datetime(date), image=None,
            arrest_article=arrest_reported, photo_reference=photo,
            category="Verified arrests" if verified else "Police blotters",
            photo_identity=(
                urlsplit(booking["source_url"]).hostname, booking["booking_number"], normalized_name(arrested_name)
            ) if photo else None,
            booking_source=booking["source_url"] if booking else None,
            details=details,
            bulletin_source=url,
        ))
    return result

def booking_details(booking, report):
    details = [("Police report", report)]
    if not booking:
        return details
    for key, label in (
        ("arrest_datetime", "Arrest date and time"), ("charges", "Reported charges"),
        ("arresting_agency", "Arresting agency"), ("city", "City"), ("county", "County"),
        ("booking_number", "Booking number"), ("disposition", "Case disposition"),
    ):
        value = booking.get(key)
        if key == "charges" and isinstance(value, list):
            value = "; ".join(v for v in value if isinstance(v, str) and v.strip())
        if isinstance(value, str) and value.strip():
            details.append((label, value.strip()))
    return details


def read_bulletin(item, bookings):
    try:
        response = requests.get(item["url"], timeout=10)
        response.raise_for_status()
        if len(response.content) > 4_000_000 or not response.content.startswith(b"%PDF"):
            return [], [], False
        reader = PdfReader(BytesIO(response.content))
        if len(reader.pages) > 10:
            return [], [], False
        raw = "\n".join(page.extract_text() or "" for page in reader.pages)
        editorial = []
        entries = parse_incidents(raw, item["url"], parsedate_to_datetime(item["date"]), bookings, editorial)
        return entries, editorial, True
    except Exception as exc:
        print("Bulletin parsing failed:", type(exc).__name__)
        return [], [], False

def build_public_safety(directory, rss, *, category_health=None):
    records = json.loads((ROOT / "public_safety.json").read_text())
    private = os.environ.get("FEEDSOVEREIGN_BOOKING_EVIDENCE")
    editorial_dir = os.environ.get("FEEDSOVEREIGN_EDITORIAL_DIR")
    private_dir = Path(editorial_dir).resolve() if editorial_dir else None
    if private_dir and private_dir.is_relative_to(directory.parent.resolve()):
        raise ValueError("Editorial records must be stored outside the published directory")
    if private:
        evidence = json.loads(private)
    elif private_dir and (private_dir / "evidence.json").exists():
        evidence = json.loads((private_dir / "evidence.json").read_text())
    else:
        evidence = []
    bookings = booking_index(evidence)
    editorial = []
    report = {agency: {"status": status, "count": 0} for agency, (_, status) in SOURCES.items()}
    items = {}
    now = datetime.now(timezone.utc)
    for row in records:
        if (row.get("record_type") == "booking_verification"
                or row.get("county") not in COUNTIES or row.get("reviewed") is not True):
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
            details = booking_details(row, row.get("report_number"))
            details = [(label, value) for label, value in details if value]
            facts = dict(details)
            verified = named_arrest and facts.get("Arrest date and time") and facts.get("Reported charges")
            items[url] = dict(
                title=title, url=url, summary=desc, date=format_datetime(date), image=None,
                reviewed_arrest=named_arrest, arrest_article=named_arrest,
                agency=row.get("agency", "Official public safety record"),
                official_release=url if named_arrest else None, details=details if named_arrest else [],
                category="Verified arrests" if verified else "Police blotters",
            )
        except (KeyError, ValueError, TypeError):
            continue
    # Publish document-level links, not individual booking records.
    bulletin = SOURCES[COPPERAS][0]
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
        report[COPPERAS]["status"] = "unavailable"
        print("Public safety bulletin unavailable:", exc)
    documents = [item for item in items.values() if "Police daily bulletin:" in item["title"]]
    documents.sort(key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    verified_documents = {url for url, _ in bookings}
    selected = documents[:3] + [item for item in documents[3:] if item["url"] in verified_documents]
    archived_urls = set()
    indexed_urls = {item["url"] for item in selected}
    for (url, _), rows in bookings.items():
        address = urlsplit(url)
        if (url in indexed_urls or address.netloc != urlsplit(bulletin).netloc
                or not address.path.startswith("/DocumentCenter/View/")):
            continue
        try:
            date = datetime.fromisoformat(rows[0]["bulletin_date"]).replace(tzinfo=timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        if date > now or date.time() != datetime.min.time():
            continue
        # Reviewed reports can be corrected after their original feed window.
        selected.append({"url": url, "date": format_datetime(date)})
        indexed_urls.add(url)
        archived_urls.add(url)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for batch, candidates, success in pool.map(partial(read_bulletin, bookings=bookings), selected):
            if not success:
                report[COPPERAS]["status"] = "bulletin_read_failed"
            editorial.extend(candidates)
            for item in batch:
                if item["url"] in archived_urls:
                    report_number = item["guid"].rsplit("#report-", 1)[-1]
                    page_name = hashlib.sha256(item["guid"].encode()).hexdigest()[:24] + ".html"
                    if ((item["url"], report_number) not in bookings
                            or not (directory.parent / "incidents" / page_name).exists()):
                        continue
                    item["archive_only"] = True
                items[item["guid"]] = item
    report[COPPERAS]["count"] = sum("#report-" in item.get("guid", "") for item in items.values())
    news = list(regional_news(now, report))
    for item in official_release_arrests(now, news):
        # A previously reviewed release keeps its existing article URL.
        if item["url"] not in items:
            items.setdefault(item["guid"], item)
    for item in news:
        items.setdefault(item["url"], item)
    entries = sorted(items.values(), key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    # Keep existing overview pages accessible, but exclude them from the publishing feed.
    pages = directory.parent / "incidents"
    pages.mkdir(parents=True, exist_ok=True)
    base = "https://cryptoqueen23.github.io/feedsovereign/incidents/"
    published_photos = prepare_photos(
        entries, directory.parent, ROOT_ASSETS / "booking-photo-unavailable.jpg"
    )
    active_pages = set()
    for item in entries:
        if "Police daily bulletin:" not in item["title"] and "#report-" not in item.get("guid", "") and not item.get("reviewed_arrest"):
            continue
        key = hashlib.sha256(item.get("guid", item["url"]).encode()).hexdigest()[:24]
        filename = key + ".html"
        agency = html.escape(item.get("agency", "Copperas Cove Police Department"))
        location = html.escape(item["title"].split(" | ")[0])
        title = html.escape(item["title"])
        description = html.escape(item["summary"])
        photo_meta, photo = image_markup(item)
        booking_link = ""
        if item.get("booking_source"):
            source = html.escape(item["booking_source"], quote=True)
            booking_link = f' <a href="{source}">Official booking record</a>.'
        if "Police daily bulletin:" in item["title"]:
            item["summary"] = "Daily police activity overview. Individual incident summaries are available in this feed. Reports and allegations do not establish guilt."
            description = html.escape(item["summary"])
        if item.get("official_release"):
            source = html.escape(item["official_release"], quote=True)
            booking_link = f' <a href="{source}">Official arrest release</a>.' + booking_link
        if item.get("bulletin_source"):
            source = html.escape(item["bulletin_source"], quote=True)
            booking_link = f' <a href="{source}">Police bulletin</a>.' + booking_link
        details = []
        for label, value in item.get("details", []):
            if label == "Arrest date and time" and re.fullmatch(r"[A-Za-z]+ [0-9]{1,2}, [0-9]{4}", value):
                label = "Arrest date"
            details.append(f"<dt>{html.escape(label)}</dt><dd>{html.escape(value)}</dd>")
        detail_html = "".join(details)
        if detail_html:
            detail_html = f"<dl>{detail_html}</dl>"
        display_date = parsedate_to_datetime(item["date"]).strftime("%B %d, %Y")
        date_label = "Release date" if item.get("official_release") else "Bulletin date"
        page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} | Central Texas Mugshots Gone Wild</title><meta property="og:title" content="{title}"><meta property="og:description" content="{description}"><meta property="og:site_name" content="Central Texas Mugshots Gone Wild">{photo_meta}<style>
        *{{box-sizing:border-box}}body{{margin:0;background:#f4f5f7;color:#18212c;font:17px/1.65 system-ui,sans-serif}}header{{background:#172332;color:white;padding:24px max(20px,calc((100% - 760px)/2));border-bottom:5px solid #d79b43}}header strong{{font-size:clamp(20px,4vw,30px);line-height:1.2;display:block}}header small{{color:#e3e7ed}}main{{max-width:800px;margin:28px auto;padding:0 18px}}article{{background:white;border:1px solid #dce0e5;border-radius:12px;padding:clamp(20px,5vw,44px)}}h1{{font-size:clamp(28px,5vw,44px);line-height:1.15;margin:12px 0 20px}}.kicker{{font-size:13px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#82500b}}.meta{{color:#4b5563;font-size:14px}}aside{{border-top:1px solid #dce0e5;margin-top:28px;padding-top:18px;font-size:14px;color:#4b5563}}footer{{max-width:760px;margin:24px auto;padding:0 20px;font-size:13px;color:#4b5563}}@media(prefers-color-scheme:dark){{body{{background:#101720;color:#edf1f5}}article{{background:#1b2532;border-color:#394655}}.meta,aside,footer{{color:#c0cbd7}}.kicker{{color:#f2bd70}}}}
        </style></head><body><header><strong>Central Texas Mugshots Gone Wild</strong><small>Local public safety reporting</small></header><main><article><div class="kicker">Police activity</div><h1>{title}</h1><p class="meta">{date_label}: {display_date} · {location}, Texas</p><p>{description}</p>{detail_html}{photo}<aside><strong>Source:</strong> {agency}.{booking_link}</aside></article></main><footer>Central Texas Mugshots Gone Wild · Public safety news</footer></body></html>"""

        (pages / filename).write_text(page, encoding="utf-8")
        active_pages.add(filename)
        item["url"] = base + filename
        item["guid"] = item["url"]
    retire_photos(pages, active_pages, published_photos)
    for archived in pages.glob("*.html"):
        original = archived.read_text(encoding="utf-8")
        cleaned = original
        for note in VERIFY_NOTES:
            cleaned = cleaned.replace(note, "")
        if cleaned != original:
            archived.write_text(cleaned, encoding="utf-8")
    entries = [
        item for item in entries
        if "Police daily bulletin:" not in item["title"] and not item.get("archive_only")
    ]
    if private_dir:
        private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = private_dir / "snapshot.json"
        staged = target.with_suffix(".tmp")
        with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as stream:
            json.dump({"sources": report, "records": editorial}, stream, indent=2)
        staged.replace(target)
    category_rows = []
    for category in ("Verified arrests", "Police blotters", "Public safety news"):
        category_entries = [item for item in entries if item.get("category") == category]
        slug = "central-texas-" + category.lower().replace(" ", "-")
        category_rows.append(write_feed(directory, rss, "Central Texas " + category.title(), slug, category_entries, now))
    if category_health is not None:
        category_health.extend(category_rows)
    name = "Central Texas Mugshots Gone Wild"
    slug = "mugshots-gone-wild"
    return write_feed(directory, rss, name, slug, entries, now)


def write_feed(directory, rss, name, slug, entries, now):
    home = "https://cryptoqueen23.github.io/feedsovereign/incidents/"
    (directory / (slug + ".xml")).write_text(rss(name, home, entries), encoding="utf-8")
    first = entries[0] if entries else {}
    return dict(
        name=name, slug=slug, status="ok" if entries else "no_items", checked=now.isoformat(),
        count=len(entries), latest=first.get("title"), latest_date=first.get("date"), summaries=len(entries),
    )
