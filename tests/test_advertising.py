import sys
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from advertising import build_advertising, schedule_campaigns, validate_plan
from advertising_dashboard import apply_form, render
from build_feeds import rss

TODAY = date(2026, 12, 8)


def plan():
    sponsor = {"id": "shop", "name": "Example Shop", "email": "private@example.com"}
    campaign = dict(id="one", advertiser_id="shop", headline="Example ad", summary="A limited offer.",
                    destination="https://example.com/", image_url="https://example.com/ad.png",
                    image_type="image/png", image_bytes=1400, starts="2026-12-08",
                    expires="2026-12-09", price="29.99", counties=["Bell"], enabled=True)
    return dict(daily_limit=1, advertisers=[sponsor],
                campaigns=[campaign, dict(campaign, id="two", counties=["Travis"])])


class AdvertisingTests(unittest.TestCase):
    def test_repeat_runs_and_revocation_keep_the_slot_consumed(self):
        p = validate_plan(plan())
        state, selected = schedule_campaigns(p, TODAY, {})
        self.assertEqual([c["id"] for c in selected], ["one"])
        self.assertEqual(schedule_campaigns(p, TODAY, state), (state, selected))
        p["campaigns"][0]["enabled"] = False
        state, selected = schedule_campaigns(p, TODAY, state)
        self.assertEqual(state["issued"], ["one"])
        self.assertEqual(selected, [])
        _, selected = schedule_campaigns(p, date(2026, 12, 9), state)
        self.assertEqual([c["id"] for c in selected], ["two"])
        self.assertEqual(schedule_campaigns(p, date(2026, 12, 10), state)[1], [])

    def test_custom_cap_can_use_two_slots(self):
        p = dict(plan(), daily_limit=2)
        _, selected = schedule_campaigns(p, TODAY, {"date": "2026-12-07", "cursor": "one"})
        self.assertEqual([row["id"] for row in selected], ["two", "one"])

    def test_writes_clear_sponsored_item_and_shares_guid_with_target(self):
        with TemporaryDirectory() as root:
            directory = Path(root) / "feeds"
            directory.mkdir()
            build_advertising(directory, rss, plan(), datetime(2026, 12, 9, 2, tzinfo=timezone.utc))
            region = ET.parse(directory / "sponsored.xml").find("./channel/item")
            bell = ET.parse(directory / "sponsored-county-bell.xml").find("./channel/item")
            travis = ET.parse(directory / "sponsored-county-travis.xml").find("./channel/item")
            self.assertEqual(region.findtext("guid"), bell.findtext("guid"))
            self.assertIsNone(travis)
            self.assertIn("2026-12-08", region.findtext("guid"))
            self.assertEqual(region.find("guid").get("isPermaLink"), "false")
            self.assertEqual(region.find("enclosure").get("type"), "image/png")
            self.assertTrue(region.findtext("title").startswith("Sponsored"))
            self.assertIn("Sponsored by Example Shop", region.findtext("description"))
            xml = (directory / "sponsored.xml").read_text()
            self.assertNotIn("private@example.com", xml)
            self.assertNotIn("29.99", xml)

    def test_invalid_configuration_clears_sponsored_feed_but_preserves_day_ledger(self):
        with TemporaryDirectory() as root:
            directory = Path(root) / "feeds"
            directory.mkdir()
            now = datetime(2026, 12, 9, 2, tzinfo=timezone.utc)
            build_advertising(directory, rss, plan(), now)
            ledger, = (directory.parent / "ads").glob("*.json")
            before = ledger.read_bytes()
            status = build_advertising(directory, rss, None, now)
            self.assertEqual(status[0]["status"], "error")
            self.assertEqual(ledger.read_bytes(), before)
            self.assertIsNone(ET.parse(directory / "sponsored.xml").find("./channel/item"))

    def test_dashboard_validates_edits(self):
        p = plan()
        self.assertIn("County targeting", render(p))
        self.assertIn("Campaign image URL", render(p))
        updated = apply_form(p, {"action": ["limit"], "daily_limit": ["0"]})
        self.assertEqual(updated["daily_limit"], 0)
        with self.assertRaises(ValueError):
            apply_form(p, {"action": ["limit"], "daily_limit": ["-1"]})
