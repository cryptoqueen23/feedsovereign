"""Publication branding and county feed routing."""

import json
from pathlib import Path
import re

PUBLICATION = json.loads((Path(__file__).resolve().parents[1] / "publication.json").read_text(encoding="utf-8"))


def county_entries(entries, county):
    for item in entries:
        # Explicit incident geography wins over agency coverage.
        if item.get("county"):
            if item["county"] == county:
                yield item
        elif county in PUBLICATION["agency_coverage"].get(item.get("agency"), ()):
            yield item


def county_slug(county):
    return "county-" + re.sub(r"[^a-z0-9]+", "-", county.casefold()).strip("-")
