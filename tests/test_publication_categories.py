import sys
from datetime import date
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from austin_arrests import case_items
from regional_sources import read_austin_news
from publication import county_entries, county_slug


class PublicationTests(unittest.TestCase):
    def test_explicit_county_takes_priority_over_agency_coverage(self):
        known = {"agency": "Copperas Cove Police Department", "county": "Lampasas"}
        coverage = {"agency": "Copperas Cove Police Department"}
        outside = {"agency": "Austin Police Department"}
        items = [known, coverage, outside]
        self.assertEqual(list(county_entries(items, "Coryell")), [coverage])
        self.assertEqual(list(county_entries(items, "Lampasas")), [known, coverage])
        self.assertEqual(list(county_entries(items, "Travis")), [])
        self.assertEqual(county_slug("McLennan"), "county-mclennan")

    def test_austin_cases_group_charges_without_subject_fields(self):
        row = dict(case_report_number="20265022724-D", occurred_date="2026-11-30T00:00:00",
                   arrest_charges="Reported offense A", subject_gender="example", name="Private")
        result, = list(case_items([
            row, row, dict(row, arrest_charges="Reported offense B"),
            dict(row, case_report_number="bad", occurred_date="not a date"),
        ], date(2026, 12, 8)))
        self.assertEqual(result["category"], "Police blotters")
        self.assertIn("November 30, 2026", result["summary"])
        self.assertIn("Reported offense A; Reported offense B", result["summary"])
        self.assertNotIn("Private", str(result))
        self.assertNotIn("subject_gender", str(result))
        updated, = list(case_items([dict(row, arrest_charges="Corrected charges")], date(2026, 12, 8)))
        self.assertEqual(result["url"], updated["url"])

    def test_austin_news_parses_original_link_and_publication_date(self):
        html = b"""
        <div class="row-container">
          <time datetime="2026-12-07T12:00:00Z">December 7</time>
          <div class="views-field-title"><a href="/police/news/official-release">Police report an arrest</a></div>
        </div>
        """
        title, link, published = next(read_austin_news(html))
        self.assertEqual(title, "Police report an arrest")
        self.assertEqual(link, "https://www.austintexas.gov/police/news/official-release")
        self.assertEqual(published.date(), date(2026, 12, 7))
