"""Match reviewed official booking evidence to a specific bulletin report."""

from collections import defaultdict
from urllib.parse import urlsplit


def public_https(url):
    if not isinstance(url, str) or any(char.isspace() or ord(char) < 32 for char in url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def normalized_name(name):
    return " ".join(name.casefold().split())


def booking_index(records):
    evidence = defaultdict(list)
    for row in records:
        if row.get("record_type") != "booking_verification" or row.get("reviewed") is not True:
            continue
        bulletin, report = row.get("bulletin_url"), row.get("report_number")
        if public_https(bulletin) and isinstance(report, str):
            evidence[(bulletin, report)].append(row)
    return evidence


def verified_booking(rows, name):
    # Conflicting reviewed records require resolution before any identity is published.
    if len(rows) != 1 or not name:
        return None
    row = rows[0]
    official_name, age = row.get("arrested_name"), row.get("age_at_booking")
    if not (
        row.get("rejected") is not True
        and row.get("source_authorized") is True
        and row.get("name_public") is True
        and row.get("arrest_verified") is True
        and public_https(row.get("source_url"))
        and type(age) is int and 18 <= age <= 120
        and isinstance(official_name, str)
        and normalized_name(official_name) == normalized_name(name)
    ):
        return None
    return row
