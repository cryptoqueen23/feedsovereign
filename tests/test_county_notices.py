import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_feeds import rss
from county_notices import BELL, LAMPASAS, bell_notice, lampasas_notice
from public_safety import build_public_safety

BELL_HTML = """<section id="page"><article>
<div class="post-title-wrap"><h2>Burn Ban Status&nbsp; (LIFTED)</h2></div>
<p><strong>October 1, 2026 (Bell County, Texas)<br>ORDER LIFTING BURN BAN</strong></p>
</article></section>"""
LAMPASAS_HTML = """<div class="story">
<a href="/upload/page/6692/docs/EmergMgt/Extreme Wildfire Danger.pdf">
Extreme Wildfire Danger</a></div>"""


class CountyNoticesTests(unittest.TestCase):
    def test_bell_requires_known_status_in_official_heading(self):
        self.assertIsNone(bell_notice("<h2>Burn Ban Status (LIFTED)</h2>"))
        self.assertIsNone(bell_notice(BELL_HTML.replace("LIFTED", "UNKNOWN")))
        lifted = bell_notice(BELL_HTML)
        active = bell_notice(BELL_HTML.replace("LIFTED", "IN EFFECT"))
        self.assertEqual(lifted["title"], "Bell County | Burn ban lifted")
        self.assertIn("October 1, 2026", lifted["summary"])
        self.assertNotEqual(lifted["guid"], active["guid"])

    def test_lampasas_accepts_only_official_pdf(self):
        self.assertIn("Extreme%20Wildfire%20Danger.pdf", lampasas_notice(LAMPASAS_HTML)["url"])
        foreign = LAMPASAS_HTML.replace("/upload/", "https://example.com/upload/")
        self.assertIsNone(lampasas_notice(foreign))

    def test_county_notices_reach_the_public_feed_without_invented_dates(self):
        status, entries = self.build_feed(
            Mock(url=BELL, text=BELL_HTML), Mock(url=LAMPASAS, text=LAMPASAS_HTML)
        )
        self.assertEqual(status["count"], 2)
        self.assertEqual(entries[0].findtext("link"), BELL)
        self.assertTrue(entries[1].findtext("link").startswith("https://www.co.lampasas.tx.us/"))
        self.assertTrue(all(item.find("pubDate") is None for item in entries))

    def test_county_failure_does_not_block_other_sources(self):
        status, entries = self.build_feed(
            requests.HTTPError("503"), Mock(url=LAMPASAS, text=LAMPASAS_HTML)
        )
        self.assertEqual(status["count"], 1)
        self.assertIn("Lampasas County", entries[0].findtext("title"))

    def build_feed(self, bell, lampasas):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "feeds"
            directory.mkdir()
            (Path(temp) / "public_safety.json").write_text("[]", encoding="utf-8")
            with patch("public_safety.ROOT", Path(temp)), patch.object(
                requests, "get", side_effect=[Mock(text=""), bell, lampasas]
            ):
                status = build_public_safety(directory, rss)
            document = ET.parse(directory / "mugshots-gone-wild.xml")
            return status, document.findall("./channel/item")
