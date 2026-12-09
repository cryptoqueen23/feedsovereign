import base64
import hashlib
from io import BytesIO
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from PIL import Image

from booking_verification import booking_index
from build_feeds import rss
from editorial import handle_review
from placeholders import DISCLOSURE
from public_safety import VERIFY_NOTES, build_public_safety, parse_incidents
from regional_sources import read_killeen, read_temple

URL = "https://www.copperascovetx.gov/DocumentCenter/View/100"
DAY = datetime(2026, 12, 7, tzinfo=timezone.utc)
RAW = "0810 26-1234 ARRESTED: EXAMPLE, JORDAN: DRIVING WHILE INTOXICATED\n"
EVIDENCE = dict(
    record_type="booking_verification", reviewed=True, bulletin_url=URL,
    report_number="26-1234", arrested_name="Jordan Example", age_at_booking=27,
    name_public=True, arrest_verified=True, source_authorized=True,
    source_url="https://example.org/bookings/one", charges=["Driving while intoxicated"],
    arrest_datetime="December 7, 2026, 8:10 a.m. CST", arresting_agency="Example Agency",
    booking_number="BOOK-1234", photo_booking_number="BOOK-1234",
    photo_url="https://example.org/photos/one.jpg", photo_reuse_permitted=True,
)


class ArrestTests(unittest.TestCase):
    def test_reviewed_exact_match_includes_photo_and_details(self):
        item, = parse_incidents(RAW, URL, DAY, booking_index([EVIDENCE]))
        self.assertIn("Jordan Example", item["title"])
        self.assertEqual(item["photo_reference"][1], EVIDENCE["photo_url"])
        self.assertIn(("Reported charges", "Driving while intoxicated"), item["details"])

    def test_minor_mismatch_duplicate_unapproved_and_ambiguous_are_anonymous(self):
        for evidence in (
            [], [dict(EVIDENCE, age_at_booking=17)], [dict(EVIDENCE, arrested_name="Alex Example")],
            [EVIDENCE, EVIDENCE], [dict(EVIDENCE, reviewed=False)],
            [dict(EVIDENCE, report_number="26-9999")], [dict(EVIDENCE, source_authorized=False)],
        ):
            with self.subTest(evidence=evidence):
                item, = parse_incidents(RAW, URL, DAY, booking_index(evidence))
                self.assertNotIn("Example", item["title"])
                self.assertIsNone(item["photo_reference"])
        item, = parse_incidents(
            RAW + " ARRESTED: SAMPLE, TAYLOR: THEFT\n", URL, DAY, booking_index([EVIDENCE])
        )
        self.assertIn("Jordan Example", item["title"])
        self.assertNotIn("Taylor Sample", item["title"])
        self.assertIsNone(item["photo_reference"])

    def test_authoritative_adulthood_evidence_does_not_require_a_booking(self):
        record = dict(
            EVIDENCE, record_type="adult_verification", age_at_booking=None,
            adult_at_arrest_confirmed=True, source_url="https://example.org/official-case-record",
            booking_number=None, photo_url=None,
        )
        review = []
        article, = parse_incidents(RAW, URL, DAY, booking_index([record]), review)
        self.assertIn("Jordan Example", article["title"])
        self.assertIsNone(article["photo_reference"])
        self.assertEqual(article["booking_source_label"], "Official adulthood evidence")
        candidate, = review[0]["candidates"]
        self.assertEqual(candidate["name_disclosure"], "Explicitly disclosed by police")
        self.assertEqual(candidate["adulthood"], "Confirmed")
        self.assertIn("No authorized photo", candidate["photo_status"])
        for changed in (
            dict(record, adult_at_arrest_confirmed=False), dict(record, age_at_arrest=17),
            dict(record, arrested_name="Avery Example"),
        ):
            item, = parse_incidents(RAW, URL, DAY, booking_index([changed]))
            self.assertNotIn("Jordan Example", item["title"])

    def test_photo_requires_separate_permission(self):
        evidence = [dict(EVIDENCE, photo_reuse_permitted=False)]
        item, = parse_incidents(RAW, URL, DAY, booking_index(evidence))
        self.assertIn("Jordan Example", item["title"])
        self.assertIsNone(item["photo_reference"])

    def test_review_controls_save_approval_then_rejection(self):
        candidates = []
        parse_incidents(RAW, URL, DAY, editorial=candidates)
        record, = candidates
        self.assertEqual(record["listed_time"], "0810")
        self.assertEqual(record["candidates"][0]["charge_line"], "DRIVING WHILE INTOXICATED")
        drafts, approved = {}, []
        handle_review(record, "edit", dict(EVIDENCE), drafts, approved)
        self.assertEqual(approved, [])
        handle_review(record, "approve", dict(EVIDENCE), drafts, approved)
        self.assertEqual(len(approved), 1)
        handle_review(record, "reject", {}, drafts, approved)
        self.assertTrue(approved[0]["rejected"])

    def test_build_preserves_legacy_article_and_rss_ids(self):
        key = hashlib.sha256((URL + "#report-26-1234").encode()).hexdigest()[:24]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "public_safety.json").write_text("[]")
            feeds = root / "public" / "feeds"
            feeds.mkdir(parents=True)
            pages = feeds.parent / "incidents"
            pages.mkdir()
            archive = pages / "archive.html"
            archive.write_text("Archived." + "".join(VERIFY_NOTES))
            with patch("public_safety.ROOT", root), patch("public_safety.requests.get") as fetch, patch(
                "public_safety.regional_news", return_value=[]
            ), patch("public_safety.official_release_arrests", return_value=[]), patch("public_safety.read_bulletin") as read:
                fetch.return_value = Mock(text='<a href="' + URL + '">December 7, 2026 (PDF)</a>')
                read.side_effect = lambda item, bookings: (parse_incidents(RAW, URL, DAY, bookings), [], True)
                with patch("public_safety.datetime") as clock:
                    clock.now.return_value = datetime(2026, 12, 8, tzinfo=timezone.utc)
                    clock.strptime.side_effect = datetime.strptime
                    image = BytesIO()
                    Image.new("RGB", (120, 120), "blue").save(image, "PNG")
                    data = "data:image/png;base64," + base64.b64encode(image.getvalue()).decode()
                    embedded = dict(EVIDENCE, photo_url=None, photo_data=data)
                    for records in ([], [dict(EVIDENCE, photo_url=None)], [embedded]):
                        with patch.dict("os.environ", {"FEEDSOVEREIGN_BOOKING_EVIDENCE": json.dumps(records)}):
                            build_public_safety(feeds, rss)
                        item = ET.parse(feeds / "mugshots-gone-wild.xml").find("./channel/item")
                        verified = ET.parse(feeds / "central-texas-verified-arrests.xml").find("./channel/item")
                        blotter = ET.parse(feeds / "central-texas-police-blotters.xml").find("./channel/item")
                        self.assertEqual(verified is not None, bool(records))
                        self.assertEqual(blotter is None, bool(records))
                        self.assertEqual(
                            DISCLOSURE in item.findtext("description"), records != [embedded]
                        )
                        self.assertEqual(item.findtext("category"), "Verified arrests" if records else "Police blotters")
                        self.assertTrue(item.findtext("guid").endswith(f"/{key}.html"))
                        self.assertEqual(item.findtext("guid"), item.findtext("link"))
                        self.assertEqual("Jordan Example" in item.findtext("title"), bool(records))
            article = (pages / f"{key}.html").read_text()
            enclosure = item.find("enclosure")
            self.assertEqual(enclosure.get("type"), "image/jpeg")
            asset = feeds.parent / "booking-photos" / enclosure.get("url").rsplit("/", 1)[-1]
            self.assertEqual(int(enclosure.get("length")), asset.stat().st_size)
            media = item.find("{http://search.yahoo.com/mrss/}content")
            self.assertEqual(media.get("url"), enclosure.get("url"))
            self.assertIn(EVIDENCE["source_url"], article)
            self.assertIn(enclosure.get("url"), article)
            self.assertIn("Case disposition: Pending", parse_incidents(
                RAW, URL, DAY, booking_index([dict(embedded, disposition="Pending")])
            )[0]["summary"])
            self.assertEqual(article.count("presumed innocent"), 2)  # Article copy and metadata
            self.assertEqual(archive.read_text(), "Archived.")

    def test_wrapped_bulletin_arrest_details_do_not_cross_report_rows(self):
        raw = (
            "0810 26-3686 ARRESTED: EXAMPLE, JORDAN ALEX: ARREST WARRANT: UNIT \n"
            "  HARASSMENT: 100 EXAMPLE STREET. \n"
            "1930 26-3963 COLLISION INVOLVING DAMAGE, WELFARE CONCERN: 200 SECOND STREET.\n"
            "  ARRESTED: SAMPLE, CASEY: DRIVING WHILE INTOXICATED \n"
            "  BAC >= 0.15: 200 SECOND STREET.\n"
            "2000 26-3964 THEFT: 300 THIRD STREET.\n"
        )
        editorial = []
        first, second, incident = parse_incidents(raw, URL, DAY, editorial=editorial)
        self.assertEqual(editorial[0]["candidates"][0]["name"], "Jordan Alex Example")
        self.assertEqual(editorial[1]["candidates"][0]["name"], "Casey Sample")
        self.assertEqual(editorial[0]["report_number"], "26-3686")
        self.assertEqual(editorial[1]["report_number"], "26-3963")
        self.assertIn("no authorized evidence", editorial[0]["name_status"])
        self.assertIn("Arrest warrant for harassment", first["summary"])
        self.assertIn("Driving while intoxicated (BAC ≥ 0.15)", second["summary"])
        self.assertNotIn("Jordan Alex Example", first["summary"])
        self.assertNotIn("SECOND STREET", second["summary"])
        self.assertFalse(incident["arrest_article"])
        self.assertEqual(len(editorial), 2)

    def test_distinguishes_arrests_from_roles_and_intent(self):
        raw = ("0800 26-1111 THEFT: suspect may be arrested.\n"
               "  VICTIM: NAME, JANE.\n"
               "0810 26-1234 ARRESTED: Jordan Example, age 25: THEFT.\n"
               "  Witness: Smith, Joan.\n"
               "  Charges: assault.\n"
               "0820 26-1235 ARRESTED: THEFT OF PROPERTY.\n"
               "0830 26-1236 THEFT: A suspect was not arrested.\n")
        first, named, unnamed, last = parse_incidents(raw, URL, DAY)
        self.assertFalse(first["arrest_article"])
        self.assertIn("Jordan Example", named["title"])
        self.assertIn("Theft", named["summary"])
        self.assertNotIn("Assault", named["summary"])
        self.assertTrue(unnamed["arrest_article"])
        self.assertIn("Theft", unnamed["summary"])
        self.assertFalse(last["arrest_article"])

    def test_multiple_arrests_keep_one_report_and_approve_each_name(self):
        raw = "0810 26-1234 ARRESTED: EXAMPLE, JORDAN: THEFT\n  ARRESTED: Casey Sample: ASSAULT\n"
        intake = []
        parse_incidents(raw, URL, DAY, editorial=intake)
        record, = intake
        drafts, approved = {}, []
        handle_review(record, "approve", dict(EVIDENCE), drafts, approved)
        handle_review(record, "approve", dict(EVIDENCE, arrested_name="Casey Sample"), drafts, approved)
        result, = parse_incidents(raw, URL, DAY, booking_index(approved))
        self.assertIn("Jordan Example", result["title"])
        self.assertIn("Casey Sample", result["title"])
        self.assertIn(("Reported arrests", "2"), result["details"])
        self.assertEqual(result["guid"], URL + "#report-26-1234")
        self.assertIsNone(result["photo_reference"])

    def test_native_news_parsers_keep_original_urls(self):
        killeen = b"<rss version='2.0'><channel><item><title>Charges filed</title><link>https://killeenpdnews.com/a</link><pubDate>Mon, 07 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"
        temple = '<div class="news-list-item"><div class="news-info"><a href="/news_detail_T13_R395.php"><h3 class="news-title">Temple Police report arrest</h3></a><div class="news-date">Dec 7, 2026</div></div></div>'
        self.assertEqual(next(read_killeen(killeen))[1], "https://killeenpdnews.com/a")
        self.assertEqual(next(read_temple(temple))[1], "https://www.templetx.gov/news_detail_T13_R395.php")


class TexasAgeReviewTests(unittest.TestCase):
    def test_seventeen_requires_both_review_flags(self):
        from booking_verification import confirms_adulthood
        from arrest_records import adult_booking
        row = dict(EVIDENCE, age_at_booking=17)
        arrest = dict(name=row["arrested_name"], age=17)
        self.assertFalse(confirms_adulthood(row))
        self.assertEqual(adult_booking(arrest, []), (None, None))
        row.update(texas_adult_proceeding_confirmed=True, age17_editorial_approved=True)
        self.assertTrue(confirms_adulthood(row))
        self.assertEqual(adult_booking(arrest, [row])[0], row["arrested_name"])
        self.assertFalse(confirms_adulthood(dict(row, age_at_booking=16)))
        self.assertFalse(confirms_adulthood(dict(row, reviewed=False)))
