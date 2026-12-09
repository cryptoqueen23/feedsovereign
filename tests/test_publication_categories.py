import sys
from datetime import date
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from austin_arrests import case_items
from regional_sources import read_austin_news, read_round_rock, release_topic
from publication import county_entries, county_slug


class PublicationTests(unittest.TestCase):
    def test_explicit_county_takes_priority_over_agency_coverage(self):
        known = {"agency": "Copperas Cove Police Department", "county": "Lampasas"}
        coverage = {"agency": "Copperas Cove Police Department"}
        outside = {"agency": "Austin Police Department"}
        items = [known, coverage, outside]
        # Multi-county agency coverage alone does not establish incident location.
        self.assertEqual(list(county_entries(items, "Coryell")), [])
        self.assertEqual(list(county_entries(items, "Lampasas")), [known])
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

    def test_round_rock_only_reads_police_cards_from_filtered_listing(self):
        page = b"""
        <div class="facetwp-template"><article class="department-category-police">
            <p class="elementor-post__title"><a href="/news/police-update/">Police update</a></p>
            <span class="elementor-post-date">December 3, 2026</span>
        </article></div>
        <article class="department-category-police">
            <p class="elementor-post__title"><a href="/news/footer-card/">Footer card</a></p>
            <span class="elementor-post-date">December 4, 2026</span>
        </article>
        """
        title, url, published = next(read_round_rock(page))
        self.assertEqual(title, "Police update")
        self.assertEqual(url, "https://www.roundrocktexas.gov/news/police-update/")
        self.assertEqual(published.date(), date(2026, 12, 3))
        self.assertEqual(len(list(read_round_rock(page))), 1)

    def test_public_safety_policy_and_custody_releases_are_eligible(self):
        self.assertEqual(
            release_topic("Round Rock Police Department discontinues use of Flock Safety technology"),
            "Discontinued use of Flock Safety technology",
        )
        self.assertEqual(
            release_topic("Hays County Sheriff’s Office Investigating Custodial Death"),
            "Death in custody",
        )
        self.assertEqual(release_topic("Man arrested in connection with theft"), "reported arrest")
        self.assertIsNone(release_topic("Holiday events in Round Rock"))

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
