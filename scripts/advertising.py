"""Validate private campaigns and publish a capped daily supply of sponsored RSS."""

from datetime import date, datetime, time, timezone
from decimal import Decimal, InvalidOperation
from email.utils import format_datetime
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from booking_verification import public_https
from publication import PUBLICATION, county_slug

HOME = "https://cryptoqueen23.github.io/feedsovereign/"
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def empty_plan():
    return {"daily_limit": 1, "advertisers": [], "campaigns": []}


def validate_plan(plan):
    if not isinstance(plan, dict) or type(plan.get("daily_limit")) is not int or not 0 <= plan["daily_limit"] <= 20:
        raise ValueError("Daily limit must be a whole number from zero to 20.")
    indexed = {}
    for group in ("advertisers", "campaigns"):
        items = plan.get(group)
        if not isinstance(items, list):
            raise ValueError(f"{group.title()} must be a list.")
        ids = set()
        for row in items:
            if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                    or not IDENTIFIER.fullmatch(row["id"]) or row["id"] in ids):
                raise ValueError(f"Invalid or duplicate ID in {group}.")
            ids.add(row["id"])
        indexed[group] = ids
    for advertiser in plan["advertisers"]:
        if not isinstance(advertiser.get("name"), str) or not advertiser["name"].strip():
            raise ValueError("Advertiser name is required.")
    for campaign in plan["campaigns"]:
        validate_campaign(campaign, indexed["advertisers"])
    return plan


def validate_campaign(row, advertisers):
    if row.get("advertiser_id") not in advertisers:
        raise ValueError("Choose an existing advertiser.")
    for field in ("headline", "summary"):
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError(f"Campaign {field} is required.")
    if not public_https(row.get("destination")) or not public_https(row.get("image_url")):
        raise ValueError("Destination and image must be public HTTPS URLs.")
    if (row.get("image_type") not in IMAGE_TYPES or type(row.get("image_bytes")) is not int
            or not 0 < row["image_bytes"] <= 6_000_000):
        raise ValueError("Supply the JPEG, PNG or WebP image MIME type and byte length.")
    try:
        starts, expires = date.fromisoformat(row["starts"]), date.fromisoformat(row["expires"])
        price = Decimal(str(row["price"]))
        if expires < starts or not price.is_finite() or not 0 <= price <= 1_000_000:
            raise ValueError()
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError("Enter valid dates and a nonnegative price in USD.") from exc
    if (not isinstance(row.get("counties"), list)
            or any(county not in PUBLICATION["county_feeds"] for county in row["counties"])):
        raise ValueError("Choose configured counties or leave targeting empty for the region.")


def schedule_campaigns(plan, today, previous):
    """Keep slots consumed for the day even when an issued campaign is canceled."""
    current = {row["id"]: row for row in plan["campaigns"] if row.get("enabled") is True
               and date.fromisoformat(row["starts"]) <= today <= date.fromisoformat(row["expires"])}
    issued = list(previous["issued"]) if previous.get("date") == today.isoformat() else []
    cursor = previous.get("cursor", "")
    slots = plan["daily_limit"] - len(issued)
    if slots > 0:
        candidates = sorted(set(current) - set(issued))
        candidates.sort(key=lambda cid: (cid <= cursor, cid))
        for cid in candidates[:slots]:
            issued.append(cid)
            cursor = cid
    return {"date": today.isoformat(), "issued": issued, "cursor": cursor}, [
        current[cid] for cid in issued[:plan["daily_limit"]] if cid in current
    ]


def advertising_items(plan, campaigns, today, zone):
    sponsors = {row["id"]: row["name"] for row in plan["advertisers"]}
    day = format_datetime(datetime.combine(today, time.min, zone))
    for row in campaigns:
        yield dict(
            title="Sponsored | " + row["headline"],
            summary=f"Sponsored by {sponsors[row['advertiser_id']]}. {row['summary']}",
            url=row["destination"], date=day, category="Sponsored",
            guid=f"urn:feedsovereign:ad:{PUBLICATION['combined_feed_slug']}:{today.isoformat()}:{row['id']}",
            guid_is_permalink=False, image=row["image_url"], image_type=row["image_type"],
            image_length=row["image_bytes"], counties=row["counties"],
        )


def load_plan(root):
    inline = os.environ.get("FEEDSOVEREIGN_ADVERTISING")
    if inline:
        return validate_plan(json.loads(inline))
    path = root / ".advertising" / "campaigns.json"
    return validate_plan(json.loads(path.read_text())) if path.exists() else empty_plan()


def build_advertising(directory, rss, plan, now=None):
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(PUBLICATION.get("timezone", "America/Chicago"))
    today = now.astimezone(zone).date()
    state = directory.parent / "ads" / (PUBLICATION["combined_feed_slug"] + ".json")
    items = []
    error = plan is None
    if not error:
        try:
            previous = json.loads(state.read_text()) if state.exists() else {}
            schedule, campaigns = schedule_campaigns(plan, today, previous)
        except (ValueError, AttributeError, TypeError, KeyError):
            print("Advertising schedule could not be read; sponsored feeds are empty.")
            error = True
        else:
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(json.dumps(schedule), encoding="utf-8")
            items = list(advertising_items(plan, campaigns, today, zone))
    feeds = [("sponsored", PUBLICATION["brand"] + " Sponsored", items)]
    feeds.extend(
        ("sponsored-" + county_slug(county), county + " County Sponsored",
         [item for item in items if not item["counties"] or county in item["counties"]])
        for county in PUBLICATION["county_feeds"]
    )
    health = []
    for slug, name, entries in feeds:
        (directory / (slug + ".xml")).write_text(rss(name, HOME, entries), encoding="utf-8")
        first = entries[0] if entries else {}
        health.append(dict(
            name=name, slug=slug, status="error" if error else "ok" if entries else "no_items",
            checked=now.isoformat(), count=len(entries), latest=first.get("title"),
            latest_date=first.get("date"), summaries=len(entries),
        ))
    return health
