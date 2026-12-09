import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_arrests import read_austin_release, read_travis_release, official_release_arrests, extract_candidate
from newsroom_claims import NewsroomClaim, case_number, explicit_claims
from unittest.mock import patch

PUBLISHED = datetime(2026, 12, 3, tzinfo=timezone.utc)
AUSTIN = """<article><div class="coh-wysiwyg">
<p><span><strong>Suspect (Arrested):</strong> Alex Example, White male, 17 years old</span></p>
<p><span><strong>Suspect (Arrested):</strong> Jordan Sample,&nbsp;Black male, 22 years old</span></p>
<p>On November 25, 2026, arrest warrants were issued for Alex Example and Jordan Sample on charges of First-Degree Murder.
On December 1, 2026, officers located Example at a location and took him into custody on the warrant.
That same day, the task force located Sample at a location and took him into custody for&nbsp;the warrant.</p>
</div></article>"""
TRAVIS = """<main><div itemprop="articleBody">
<p>FOR IMMEDIATE RELEASE: November 28, 2026</p>
<p>At 10:24 pm on November 27, 2026, a call was received. Deputies responded to the scene.</p>
<p>Suspect Jordan Sample, 22, of Austin, was arrested on scene and is charged with Murder.</p>
</div></main>"""


class OfficialReleaseTests(unittest.TestCase):
    def test_austin_uses_custody_date_and_excludes_minor(self):
        record, = read_austin_release(BeautifulSoup(AUSTIN, "html.parser"), PUBLISHED)
        self.assertEqual(record[:3], ("Jordan Sample", "December 1, 2026", "First-Degree Murder"))

    def test_austin_requires_a_matching_custody_statement(self):
        report = AUSTIN.replace("located Sample at", "located Unrelated at")
        self.assertEqual(list(read_austin_release(BeautifulSoup(report, "html.parser"), PUBLISHED)), [])

    def test_travis_reads_explicit_on_scene_arrest_and_charge(self):
        record, = read_travis_release(BeautifulSoup(TRAVIS, "html.parser"))
        self.assertEqual(record[:3], ("Jordan Sample", "November 27, 2026", "Murder"))
        for modified in (TRAVIS.replace("22,", "17,"), TRAVIS.replace("November 27, 2026", "recently")):
            self.assertEqual(list(read_travis_release(BeautifulSoup(modified, "html.parser"))), [])

    def test_dated_police_update_enriches_rss_without_unverified_identity(self):
        release = (
            "UPDATE: On December 1, 2026, Austin Police (APD) officers arrested "
            "Jordan Soto-Sample without incident. Soto-Sample was charged with Attempted Burglary "
            "and transported to the county jail. ORIGINAL RELEASE: Case: 26-3050287"
        )
        claim, = explicit_claims([release])
        self.assertEqual(claim, NewsroomClaim("Jordan Soto-Sample", None, "December 1, 2026", "Attempted Burglary"))
        report = case_number(release)
        self.assertEqual(report, "26-3050287")
        url = "https://www.austintexas.gov/police/news/example"
        candidate = (url, PUBLISHED, "Austin Police Department", "Austin")
        news = [dict(url=url, published_at=PUBLISHED, publication_topic="reported arrest")]
        editorial = []
        now = datetime(2026, 12, 8, tzinfo=timezone.utc)
        with patch("release_arrests.travis_candidates", return_value=[]), patch(
            "release_arrests.extract_candidate", return_value=(candidate, [], report, [claim])
        ):
            self.assertEqual(list(official_release_arrests(now, news, editorial=editorial)), [])
            self.assertIn(report, news[0]["summary"])
            self.assertIn("Attempted Burglary", news[0]["summary"])
            self.assertNotIn("Jordan", news[0]["summary"])
            self.assertEqual(editorial[0]["candidates"][0]["name"], "Jordan Soto-Sample")
            evidence = dict(arrested_name=claim.name, age_at_booking=28,
                            source_authorized=True, name_public=True, arrest_verified=True,
                            source_url="https://example.org/official-record")
            published, = official_release_arrests(now, news, bookings={(url, report): [evidence]})
            self.assertIn("Jordan Soto-Sample", published["title"])
            self.assertIn(("Police report", report), published["details"])

    def test_name_first_arrest_and_unrelated_charge_subject(self):
        record, = explicit_claims([
            "Jordan Sample (22) was arrested on December 1, 2026 and charged with Burglary."
        ])
        self.assertEqual(record.age, 22)
        result = explicit_claims([
            "On December 1, 2026, deputies arrested Jordan Sample without incident. "
            "Unrelated was charged with Burglary.",
            "On December 1, 2026, deputies identified Jordan Sample as a suspect."
        ])
        self.assertEqual(list(result), [])

    def test_warrant_only_is_not_custody_and_dated_warrant_followup_is(self):
        warrant = "An Arrest Warrant for Murder was issued on 47-Year-Old Jordan Alex Sample."
        self.assertEqual(list(explicit_claims([warrant])), [])
        followup = " On May 14th, 2026 Sample was located in another county and placed under arrest by deputies."
        record, = explicit_claims([warrant + followup])
        self.assertEqual(record, NewsroomClaim("Jordan Alex Sample", 47, "May 14, 2026", "Murder"))
        self.assertEqual(list(explicit_claims([warrant + followup.replace(" Sample ", " Unrelated ")])), [])

class RoundRockReleaseTests(unittest.TestCase):
    def test_source_body_requires_dated_custody(self):
        url = "https://www.roundrocktexas.gov/news/arrest-update/"
        candidate = (url, PUBLISHED, "Round Rock Police Department", "Round Rock")
        template = '<main><div class="elementor-widget-theme-post-content"><p>{}</p><p>Police report: 26-1234</p></div></main>'
        for statement, count in [
            ("Jordan Sample (22) was arrested on December 1, 2026 and charged with Burglary.", 1),
            ("Jordan Sample, 22, was later taken into custody and charged with Burglary.", 0),
        ]:
            with patch("release_arrests.read_page", return_value=BeautifulSoup(template.format(statement), "html.parser")):
                _, _, report, claims = extract_candidate(candidate)
            self.assertEqual(report, "26-1234")
            self.assertEqual(len(claims), count)

    def test_newsroom_photo_requires_matching_reviewed_booking(self):
        url = "https://www.roundrocktexas.gov/news/arrest-update/"
        candidate = (url, PUBLISHED, "Round Rock Police Department", "Round Rock")
        newsroom = [dict(url=url, published_at=PUBLISHED, publication_topic="reported arrest")]
        claim = NewsroomClaim("Jordan Sample", 22, "December 1, 2026", "Burglary")
        evidence = dict(arrested_name=claim.name, age_at_booking=22, source_authorized=True,
                        name_public=True, arrest_verified=True, source_url="https://example.gov/booking/1",
                        photo_url="https://example.gov/booking/1.jpg", photo_reuse_permitted=True,
                        booking_number="1", photo_booking_number="1")
        with patch("release_arrests.travis_candidates", return_value=[]), patch(
            "release_arrests.extract_candidate", return_value=(candidate, [], "26-1234", [claim])
        ):
            def article(row):
                result, = official_release_arrests(PUBLISHED, newsroom, bookings={(url, "26-1234"): [row]})
                return result
            self.assertEqual(article(evidence)["photo_identity"], ("example.gov", "1", "jordan sample"))
            self.assertIsNone(article(dict(evidence, photo_booking_number="2"))["photo_reference"])
            self.assertIsNone(article(dict(evidence, arrested_name="Different Person"))["photo_reference"])
