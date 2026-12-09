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

from arrest_records import adult_booking, read_arrest_fields
from booking_photos import image_markup, photo_reference, prepare_photos, retire_photos
from booking_verification import EVIDENCE_TYPES, booking_index, confirms_adulthood, normalized_name
from placeholders import DISCLOSURE, PlaceholderLibrary
from publication import PUBLICATION, county_entries, county_slug
from release_arrests import official_release_arrests
from regional_sources import COPPERAS, SOURCES, regional_news, retained_news

ROOT = Path(__file__).resolve().parents[1]
VERIFY_NOTES = (
    " The bulletin identifies an arrestee; age verification is pending.",
    " The record includes explicit arrest wording; the person and charge relationship require verification.",
)


def reported_arrest_reason(candidates):
    """Use known offense labels without copying names or street addresses from the PDF."""
    reasons = []
    for arrest in candidates:
        text = arrest["charge_line"].upper()
        label = None
        if "DRIVING WHILE INTOXICATED" in text:
            label = "Driving while intoxicated"
            bac = re.search(r"\bBAC\s*(>=|≥|>|=)\s*(0[.]\d{1,3})\b", text)
            if bac:
                operator = "≥" if bac[1] in {">=", "≥"} else bac[1]
                label += f" (BAC {operator} {bac[2]})"
        elif "HARASSMENT" in text:
            label = "Harassment"
        else:
            labels = (
                ("THEFT", "Theft"), ("ASSAULT", "Assault"),
                ("CRIMINAL MISCHIEF", "Criminal mischief"),
                ("FRAUDULENT USE", "Reported identity-related fraud"),
                ("VIOLATE PROTECTIVE ORDER", "Reported protective order violation"),
                ("RECKLESS DAMAGE", "Property damage"),
            )
            label = next((value for key, value in labels if re.search(r"\b" + key + r"\b", text)), None)
        if re.search(r"\b(?:ARREST WARRANT|WARRANT FOR)\b", text):
            label = f"Arrest warrant for {label.lower()}" if label else "Arrest warrant"
        if label and label not in reasons:
            reasons.append(label)
    return "; ".join(reasons)


def name_review_status(candidates, evidence, arrested_name):
    if len(candidates) > 1:
        return "Multiple named arrests in this report. Verify each person separately."
    if arrested_name:
        return "Verified adult"
    if not candidates:
        return "No unambiguous name followed the arrest marker."
    source_age = candidates[0].get("age")
    if source_age is not None and not 18 <= source_age <= 120:
        return "The age in the named arrest field does not verify adulthood."
    if not evidence:
        return "Bulletin has no adult age and no authorized evidence matches this report and name."
    if len(evidence) > 1:
        return "More than one reviewed record matches this report."
    row = evidence[0]
    if row.get("rejected"):
        return "Rejected during editorial review."
    if not row.get("source_authorized") or not row.get("name_public") or not row.get("arrest_verified"):
        return "Evidence lacks authorized access, public name disclosure, or arrest confirmation."
    name = row.get("arrested_name")
    if not isinstance(name, str) or normalized_name(name) != normalized_name(candidates[0]["name"]):
        return "Reviewed name does not match the bulletin."
    if not confirms_adulthood(row):
        return "Reviewed evidence does not confirm adulthood."
    return "Reviewed evidence lacks a valid official source citation."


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
        arrests = read_arrest_fields(original)
        candidates = [arrest for arrest in arrests if arrest["name"]]
        arrest_reported = bool(arrests)
        if not category and not arrest_reported:
            continue
        category = category or "Police activity"
        title = "Copperas Cove | " + (category if category.startswith("Reported ") else category + " report")
        if arrest_reported:
            title = "Copperas Cove | Arrest reported: " + re.sub(r"^reported ", "", category.lower())
        evidence = bookings.get((url, report), [])
        verified_people = [adult_booking(arrest, evidence) for arrest in candidates]
        verified_names = list(dict.fromkeys(name for name, _ in verified_people if name))
        arrested_name = ", ".join(verified_names) or None
        booking = verified_people[0][1] if len(arrests) == 1 and verified_people else None
        reason = reported_arrest_reason(arrests)
        photo = photo_reference(booking)
        details = booking_details(booking, report)
        if not any(label == "City" for label, _ in details):
            details.append(("City", "Copperas Cove"))
        if arrest_reported:
            details.append(("Bulletin time", f"{listed_time[:2]}:{listed_time[2:]}"))
        if reason:
            details.append(("Bulletin arrest reason", reason))
        if len(arrests) > 1:
            for name, record in verified_people:
                if name and record:
                    details.extend(
                        (f"{label} for {name}", value)
                        for label, value in booking_details(record, report)[1:]
                    )
            details.append(("Reported arrests", str(len(arrests))))
            for index, arrest in enumerate(arrests, 1):
                arrest_reason = reported_arrest_reason([arrest])
                if arrest_reason:
                    name = next(
                        (public_name for public_name in verified_names
                         if arrest["name"] and normalized_name(public_name) == normalized_name(arrest["name"])),
                        None,
                    )
                    label = f"Reported reason for {name}" if name else f"Arrest {index} reported reason"
                    details.append((label, arrest_reason))
        if arrested_name:
            # The bulletin category is an incident classification, not a verified booking charge.
            title = "Copperas Cove | Arrest reported: " + arrested_name
        if editorial is not None and arrest_reported:
            editorial.append(dict(
                agency=COPPERAS, bulletin_url=url, report_number=report,
                bulletin_date=date.date().isoformat(), listed_time=listed_time,
                candidates=[
                    dict(
                        candidate, name_disclosure="Explicitly disclosed by police",
                        adulthood="Confirmed" if name else "Unknown",
                        photo_status="Authorized reference on file" if len(arrests) == 1 and photo
                                     else "No authorized photo available for publication",
                    )
                    for candidate, (name, _) in zip(candidates, verified_people)
                ],
                verified=bool(arrested_name), photo=bool(photo), arrest_count=len(arrests),
                name_status=name_review_status(candidates, evidence, arrested_name),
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
        if reason:
            description = f"Bulletin arrest reason: {reason}. " + description
        if arrested_name:
            label = "Officially reported adult arrestee" if len(verified_names) == 1 else "Officially reported adult arrestees"
            description = f"{label}: {arrested_name}. " + description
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
            arrest_article=arrest_reported, photo_reference=photo, agency=COPPERAS,
            reported_offense=original + " " + facts.get("Reported charges", ""),
            category="Verified arrests" if verified else "Police blotters",
            photo_identity=(
                urlsplit(booking["source_url"]).hostname, booking["booking_number"], normalized_name(arrested_name)
            ) if photo else None,
            booking_source=booking["source_url"] if booking else None,
            booking_source_label="Official adulthood evidence" if booking and booking.get("record_type") == "adult_verification"
                                 else "Official booking record",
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
        if (row.get("record_type") in EVIDENCE_TYPES
                or row.get("county") not in PUBLICATION["county_feeds"] or row.get("reviewed") is not True):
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
                agency=row.get("agency", "Official public safety record"), county=row["county"],
                official_release=url if named_arrest else None, details=details if named_arrest else [],
                category="Verified arrests" if verified else "Police blotters",
            )
        except (KeyError, ValueError, TypeError):
            continue
    backfill_days = int(os.environ.get("FEEDSOVEREIGN_BULLETIN_BACKFILL_DAYS", "0"))
    if not 0 <= backfill_days <= 31:
        raise ValueError("FEEDSOVEREIGN_BULLETIN_BACKFILL_DAYS must be between 0 and 31")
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
            if urlsplit(url).hostname != urlsplit(bulletin).hostname or not now-timedelta(days=max(14, backfill_days)) <= date <= now:
                continue
            items[url] = dict(title="Copperas Cove | Police daily bulletin: " + match.group(1), url=url, summary="Official daily police activity bulletin. Information is preliminary and may change. Arrests are not convictions.", date=format_datetime(date), image=None)
    except requests.RequestException as exc:
        report[COPPERAS]["status"] = "unavailable"
        print("Public safety bulletin unavailable:", exc)
    documents = [item for item in items.values() if "Police daily bulletin:" in item["title"]]
    for item in documents:
        if parsedate_to_datetime(item["date"]) < now - timedelta(days=14):
            item["archive_only"] = True
    documents.sort(key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    verified_documents = {url for url, _ in bookings}
    selected = documents[:3] + [item for item in documents[3:] if item["url"] in verified_documents]
    selected = [item for item in selected if not item.get("archive_only")]
    active_urls = {item["url"] for item in selected}
    historical = [
        item for item in documents if item["url"] not in active_urls
        and now - timedelta(days=backfill_days) <= parsedate_to_datetime(item["date"])
    ]
    selected.extend(historical)
    backfill_urls = {item["url"] for item in historical}
    archived_urls = set(backfill_urls)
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
                    if item["url"] in backfill_urls:
                        if not item.get("arrest_article"):
                            continue
                    elif ((item["url"], report_number) not in bookings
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
    prior = directory / (PUBLICATION["combined_feed_slug"] + ".xml")
    for item in retained_news(prior, now, report):
        items.setdefault(item["url"], item)
    entries = sorted(items.values(), key=lambda item: parsedate_to_datetime(item["date"]), reverse=True)
    # Keep existing overview pages accessible, but exclude them from the publishing feed.
    pages = directory.parent / "incidents"
    pages.mkdir(parents=True, exist_ok=True)
    base = "https://cryptoqueen23.github.io/feedsovereign/incidents/"
    from exclusions import excluded
    entries = [item for item in entries if not excluded(item["url"], item.get("guid"), base + hashlib.sha256(item.get("guid", item["url"]).encode()).hexdigest()[:24] + ".html")]
    for archived in pages.glob("*.html"):
        if excluded(base + archived.name): archived.unlink()
    placeholders = PlaceholderLibrary(directory.parent)
    published_photos = prepare_photos(entries, directory.parent, placeholders)
    brand = html.escape(PUBLICATION["brand"])
    technology = html.escape(PUBLICATION["technology"])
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
        meta_description = f"{DISCLOSURE} {description}" if item.get("image_placeholder") else description
        booking_link = ""
        if item.get("booking_source"):
            source = html.escape(item["booking_source"], quote=True)
            label = html.escape(item["booking_source_label"])
            booking_link = f' <a href="{source}">{label}</a>.'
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
        page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} | {brand}</title><meta property="og:title" content="{title}"><meta property="og:description" content="{meta_description}"><meta property="og:site_name" content="{brand}">{photo_meta}<style>
        *{{box-sizing:border-box}}body{{margin:0;background:#f4f5f7;color:#18212c;font:17px/1.65 system-ui,sans-serif}}header{{background:#172332;color:white;padding:24px max(20px,calc((100% - 760px)/2));border-bottom:5px solid #d79b43}}header strong{{font-size:clamp(20px,4vw,30px);line-height:1.2;display:block}}header small{{color:#e3e7ed}}main{{max-width:800px;margin:28px auto;padding:0 18px}}article{{background:white;border:1px solid #dce0e5;border-radius:12px;padding:clamp(20px,5vw,44px)}}h1{{font-size:clamp(28px,5vw,44px);line-height:1.15;margin:12px 0 20px}}.kicker{{font-size:13px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#82500b}}.meta{{color:#4b5563;font-size:14px}}aside{{border-top:1px solid #dce0e5;margin-top:28px;padding-top:18px;font-size:14px;color:#4b5563}}footer{{max-width:760px;margin:24px auto;padding:0 20px;font-size:13px;color:#4b5563}}@media(prefers-color-scheme:dark){{body{{background:#101720;color:#edf1f5}}article{{background:#1b2532;border-color:#394655}}.meta,aside,footer{{color:#c0cbd7}}.kicker{{color:#f2bd70}}}}
        </style></head><body><header><strong>{brand}</strong><small>Local public safety reporting</small></header><main><article><div class="kicker">Police activity</div><h1>{title}</h1><p class="meta">{date_label}: {display_date} · {location}, Texas</p><p>{description}</p>{detail_html}{photo}<aside><strong>Source:</strong> {agency}.{booking_link}</aside></article></main><footer>Powered by {technology}</footer></body></html>"""

        (pages / filename).write_text(page, encoding="utf-8")
        active_pages.add(filename)
        item["url"] = base + filename
        item["guid"] = item["url"]
    retire_photos(pages, active_pages, published_photos, placeholders)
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
        slug = county_slug(PUBLICATION["region"]).removeprefix("county-") + "-" + category.lower().replace(" ", "-")
        category_rows.append(write_feed(directory, rss, PUBLICATION["region"] + " " + category.title(), slug, category_entries, now))
    for county in PUBLICATION["county_feeds"]:
        local = list(county_entries(entries, county))
        county_health = write_feed(
            directory, rss,
            PUBLICATION.get("county_feed_titles", {}).get(county, f"{county} County Public Safety"),
            county_slug(county),
            local, now,
            channel_description=f"Public safety reporting for {county} County. Includes agencies serving "
                                "the county when an incident’s county is unspecified.",
        )
        county_health["county"] = county
        county_health["content_counts"] = {
            "verified_arrests": sum(item.get("category") == "Verified arrests" for item in local),
            "reported_arrests": sum(bool(item.get("arrest_article")) for item in local),
            "police_blotters": sum(item.get("category") == "Police blotters" for item in local),
            "public_safety_news": sum(item.get("category") == "Public safety news" for item in local),
        }
        county_health["source_review"] = PUBLICATION.get("county_source_review", {}).get(county)
        category_rows.append(county_health)
    if category_health is not None:
        category_health.extend(category_rows)
    name = PUBLICATION["brand"]
    slug = PUBLICATION["combined_feed_slug"]
    return write_feed(directory, rss, name, slug, entries, now)


def write_feed(directory, rss, name, slug, entries, now, *, channel_description=None):
    home = "https://cryptoqueen23.github.io/feedsovereign/incidents/"
    (directory / (slug + ".xml")).write_text(rss(name, home, entries, channel_description=channel_description), encoding="utf-8")
    first = entries[0] if entries else {}
    return dict(
        name=name, slug=slug, status="ok" if entries else "no_items", checked=now.isoformat(),
        count=len(entries), latest=first.get("title"), latest_date=first.get("date"), summaries=len(entries),
    )
