"""Match reviewed official adulthood evidence to a specific bulletin arrest."""

from collections import defaultdict
from urllib.parse import urlsplit

EVIDENCE_TYPES = {"booking_verification", "adult_verification"}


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
        if row.get("record_type") not in EVIDENCE_TYPES or row.get("reviewed") is not True:
            continue
        bulletin, report = row.get("bulletin_url"), row.get("report_number")
        if public_https(bulletin) and isinstance(report, str):
            evidence[(bulletin, report)].append(row)
    return evidence


def eligible_age(age, row):
    return type(age) is int and (
        18 <= age <= 120 or (
            age == 17 and row.get("reviewed") is True
            and row.get("texas_adult_proceeding_confirmed") is True
            and row.get("age17_editorial_approved") is True
        )
    )


def confirms_adulthood(row):
    if row.get("record_type") == "adult_verification":
        age = row.get("age_at_arrest")
        return (eligible_age(age, row) if age is not None
                else row.get("adult_at_arrest_confirmed") is True)
    age = row.get("age_at_booking")
    return eligible_age(age, row)


def verified_booking(rows, name):
    # Conflicting reviewed records require resolution before any identity is published.
    if len(rows) != 1 or not name:
        return None
    row = rows[0]
    official_name = row.get("arrested_name")
    if not (
        row.get("rejected") is not True
        and row.get("source_authorized") is True
        and row.get("name_public") is True
        and row.get("arrest_verified") is True
        and public_https(row.get("source_url"))
        and confirms_adulthood(row)
        and isinstance(official_name, str)
        and normalized_name(official_name) == normalized_name(name)
    ):
        return None
    return row
