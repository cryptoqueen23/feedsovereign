"""Publish non-identifying case summaries from Austin's public-domain arrests API."""

from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

API = "https://data.austintexas.gov/resource/9tem-ywan.json"
DATASET = "https://data.austintexas.gov/Public-Safety/APD-Arrests/9tem-ywan"
NAME = "Austin Police Arrest Reports"
SLUG = "austin-police-arrest-reports"
FIELDS = "case_report_number,occurred_date,arrest_charges"
DISCLAIMER = "Reported charges are allegations. A person charged with a crime is presumed innocent unless proven guilty."


def case_items(rows, today):
    cases = {}
    for row in rows:
        number, raw_date, charges = (row.get(key) for key in FIELDS.split(","))
        if not isinstance(number, str) or not number.strip() or not isinstance(charges, str):
            continue
        try:
            occurred = date.fromisoformat(raw_date[:10])
        except (TypeError, ValueError):
            continue
        reported = {" ".join(charge.split()) for charge in charges.split(";") if charge.strip()}
        if not reported or not today - timedelta(days=30) <= occurred <= today:
            continue
        case = cases.setdefault(number, {"occurred": occurred, "charges": set()})
        case["charges"].update(reported)
        case["occurred"] = min(case["occurred"], occurred)
    for number, case in cases.items():
        link = API + "?" + urlencode({"case_report_number": number, "$select": FIELDS})
        charges = "; ".join(sorted(case["charges"], key=str.casefold))
        yield dict(
            title=f"Austin Police | Arrest report {number}", url=link,
            summary=f"Austin Police Department lists {charges} for report {number}, "
                    f"with an occurrence date of {case['occurred']:%B %d, %Y}. {DISCLAIMER}",
            category="Police blotters",
        )


def build_austin_arrests(directory, rss):
    from xml.etree import ElementTree as ET

    now = datetime.now(timezone.utc)
    target = directory / (SLUG + ".xml")
    status = "ok"
    try:
        response = requests.get(API, params={
            "$select": FIELDS,
            "$where": f"occurred_date >= '{now.date() - timedelta(days=30)}T00:00:00'",
            "$order": "occurred_date DESC, case_report_number DESC",
            "$limit": 200,
        }, timeout=12)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Unexpected Austin arrests response")
        items = list(case_items(rows, now.date()))[:60]
        target.write_text(rss(NAME, DATASET, items), encoding="utf-8")
        status = "ok" if items else "no_items"
    except (requests.RequestException, ValueError) as error:
        status = "error"
        print("Austin arrests API unavailable:", type(error).__name__)
        if not target.exists():
            target.write_text(rss(NAME, DATASET, []), encoding="utf-8")
    published = ET.parse(target).findall("./channel/item")
    return dict(
        name=NAME, slug=SLUG, status=status, checked=now.isoformat(),
        count=len(published), latest=published[0].findtext("title") if published else None,
        latest_date=None, summaries=len(published),
    )
