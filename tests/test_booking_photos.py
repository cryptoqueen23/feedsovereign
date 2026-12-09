import base64
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from placeholders import (
    CATEGORIES, DISCLOSURE, DIRECTORY, SOURCE, VARIATIONS, PlaceholderLibrary,
    offense_category, source_name, variant_for,
)
from booking_photos import (
    as_jpeg, image_markup, photo_reference, prepare_photos, read_photo, retire_photos,
)


def image_bytes(fmt):
    buffer = BytesIO()
    Image.new("RGB", (140, 175), "orange").save(buffer, fmt)
    return buffer.getvalue()


class PhotoTests(unittest.TestCase):
    def test_library_has_five_unique_assets_per_category(self):
        files = [
            SOURCE / source_name(category, variant)
            for category in (*CATEGORIES, "neutral", "unknown")
            for variant in VARIATIONS
        ]
        self.assertEqual(len(files), 55)
        self.assertEqual(len({file.read_bytes() for file in files}), 55)
        self.assertEqual({variant_for(str(i)) for i in range(200)}, set(VARIATIONS))

    def test_offense_selection_prioritizes_sensitive_cases(self):
        self.assertEqual(offense_category("Theft and homicide"), "neutral")
        self.assertEqual(offense_category("Domestic violence and property theft"), "neutral")
        self.assertEqual(offense_category("Identity theft"), "fraud")
        self.assertEqual(offense_category("Evading arrest"), "evading")
        self.assertEqual(offense_category("Driving while intoxicated"), "dwi")
        self.assertEqual(offense_category("Information unavailable"), "unknown")
        with tempfile.TemporaryDirectory() as root:
            library = PlaceholderLibrary(Path(root))
            path, length = library.select("same article", "Theft")
            self.assertEqual(library.select("same article", "Theft"), (path, length))
            self.assertIn("/theft-", path)
            with Image.open(Path(root) / path) as card:
                self.assertEqual((card.format, card.size), ("JPEG", (1200, 630)))

    def test_placeholder_caption_discloses_art_without_repeating_the_alt(self):
        _, markup = image_markup({
            "image": "https://cryptoqueen23.github.io/feedsovereign/assets/ai.jpg",
            "image_placeholder": True,
        })
        self.assertEqual(markup.count(DISCLOSURE), 1)
        self.assertIn('alt="Illustration used in place of a booking photograph"', markup)

    def test_embedded_supported_formats_and_real_mime(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            with self.subTest(fmt=fmt):
                data = f"data:image/{fmt.lower()};base64," + base64.b64encode(image_bytes(fmt)).decode()
                result = as_jpeg(*read_photo(None, data))
                with Image.open(BytesIO(result)) as jpeg:
                    self.assertEqual(jpeg.format, "JPEG")
                    self.assertEqual(jpeg.size, (140, 175))
        with self.assertRaises(ValueError):
            as_jpeg(image_bytes("PNG"), "JPEG")

    def test_url_extraction_checks_transport_and_bytes(self):
        response = MagicMock(status_code=200)
        response.__enter__.return_value = response
        response.iter_content.return_value = [image_bytes("WEBP")]
        with patch("booking_photos.requests.get", return_value=response) as fetch:
            data, fmt = read_photo("https://official.example/photo", None)
            self.assertEqual(as_jpeg(data, fmt)[:2], b"\xff\xd8")
            self.assertFalse(fetch.call_args.kwargs["allow_redirects"])
            response.status_code = 302
            with self.assertRaises(ValueError):
                read_photo("https://official.example/photo", None)

    def test_reference_requires_same_official_booking_number(self):
        evidence = dict(age_at_booking=30, photo_reuse_permitted=True, booking_number="1", photo_booking_number="2",
                        source_url="https://official.example/bookings/1", photo_url="https://official.example/image/2")
        self.assertIsNone(photo_reference(evidence))
        self.assertIsNotNone(photo_reference(dict(evidence, photo_booking_number="1")))
        self.assertIsNone(photo_reference(dict(evidence, photo_booking_number="1", age_at_booking=17)))

    def test_conflicts_withhold_and_withdrawal_removes_archive_asset(self):
        reference = ("https://official.example/record", "https://official.example/image", None)
        subject = dict(arrest_article=True, url="https://official.example/record", photo_identity=("official.example", "1", "example adult"),
                       photo_reference=reference)
        other = dict(subject, photo_identity=("official.example", "2", "another adult"))
        with tempfile.TemporaryDirectory() as root, patch(
            "booking_photos.read_photo", return_value=(image_bytes("JPEG"), None)
        ):
            public = Path(root)
            library = PlaceholderLibrary(public)
            self.assertEqual(prepare_photos([subject, other], public, library), set())
            self.assertTrue(subject["image_placeholder"])
            same_booking = dict(subject)
            published = prepare_photos([subject, same_booking], public, library)
            self.assertEqual(len(published), 1)
            self.assertEqual(subject["image"], same_booking["image"])
            pages = public / "incidents"
            pages.mkdir()
            page = pages / "test.html"
            page.write_text("".join(image_markup(subject)))
            retire_photos(pages, set(), set(), library)
            self.assertIn(DIRECTORY + "/neutral-", page.read_text())
            self.assertIn(DISCLOSURE, page.read_text())
            self.assertEqual(list((public / "booking-photos").glob("*")), [])
