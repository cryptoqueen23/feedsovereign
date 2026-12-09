"""Prepare approved booking images for HTML, social previews and podcast-style RSS readers."""

import base64
from collections import defaultdict
from hashlib import sha256
from html import escape
from io import BytesIO
import re

from PIL import Image, ImageOps
import requests

from booking_verification import public_https
from placeholders import DISCLOSURE, LEGACY_URL

MAX_BYTES = 6_000_000
MAX_PIXELS = 16_000_000
FORMATS = {"JPEG", "PNG", "WEBP"}
PUBLIC = "https://cryptoqueen23.github.io/feedsovereign/"
MANAGED_NAME = re.compile(r"[a-f0-9]{64}\.jpg")
MEDIA_MARKERS = (
    "<!-- booking-image-meta:start -->", "<!-- booking-image-meta:end -->",
    "<!-- booking-image:start -->", "<!-- booking-image:end -->",
)


def photo_reference(booking):
    if not booking or booking.get("photo_reuse_permitted") is not True:
        return None
    age = booking.get("age_at_booking")
    if type(age) is not int or not 18 <= age <= 120:
        return None
    number = booking.get("booking_number")
    if not isinstance(number, str) or not number.strip() or number != booking.get("photo_booking_number"):
        return None
    url, embedded = booking.get("photo_url"), booking.get("photo_data")
    source = booking.get("photo_source_url") or booking["source_url"]
    # An evidence row must point to one image and an official public citation.
    if not public_https(source) or bool(url) == bool(embedded):
        return None
    if url and not public_https(url):
        return None
    return (source, url, embedded)


def read_photo(url, embedded):
    if embedded:
        if not isinstance(embedded, str) or len(embedded) > 8_000_100:
            raise ValueError("Embedded image too large")
        mime, separator, payload = embedded.partition(",")
        media_formats = {
            "data:image/jpeg;base64": "JPEG", "data:image/png;base64": "PNG",
            "data:image/webp;base64": "WEBP",
        }
        if not separator or mime.lower() not in media_formats:
            raise ValueError("Unsupported embedded image")
        return base64.b64decode(payload, validate=True), media_formats[mime.lower()]
    with requests.get(url, timeout=(5, 10), stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Image URL did not return HTTP 200")
        content = bytearray()
        for chunk in response.iter_content(65536):
            content.extend(chunk)
            if len(content) > MAX_BYTES:
                raise ValueError("Image download too large")
    return content, None


def as_jpeg(content, expected_format):
    if len(content) > MAX_BYTES:
        raise ValueError("Image too large")
    with Image.open(BytesIO(content), formats=list(FORMATS)) as image:
        if expected_format and image.format != expected_format:
            raise ValueError("Embedded MIME type disagrees with image")
        if image.width * image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
            raise ValueError("Unsupported dimensions or animated image")
        picture = ImageOps.exif_transpose(image).convert("RGBA")
        picture.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", picture.size, "white")
        canvas.paste(picture, mask=picture.getchannel("A"))
        result = BytesIO()
        canvas.save(result, "JPEG", quality=90, optimize=True)
        return result.getvalue()


def prepare_photos(entries, public_dir, placeholders):
    """Group identical output by content and withhold reuse across different adult identities."""
    media = public_dir / "booking-photos"
    groups = defaultdict(list)
    assets = {}
    downloads = {}
    booking_names = defaultdict(set)
    for item in entries:
        if not item.get("arrest_article"):
            continue
        identity = item.get("guid", item["url"])
        reported = item.get("reported_offense") or item.get("summary", "")
        path, length = placeholders.select(identity, reported)
        item.update(image=PUBLIC + path, image_length=length, image_placeholder=True)
        reference = item.get("photo_reference")
        if not reference:
            continue
        source, url, embedded = reference
        host, booking_number, name = item["photo_identity"]
        booking_names[(host, booking_number)].add(name)
        locator = (url, embedded)
        if locator not in downloads:
            try:
                downloads[locator] = as_jpeg(*read_photo(*locator))
            except (requests.RequestException, OSError, ValueError, Image.DecompressionBombError) as error:
                print("Booking image unavailable:", type(error).__name__)
                downloads[locator] = None
        asset = downloads[locator]
        if asset is None:
            continue
        digest = sha256(asset).hexdigest()
        assets[digest] = asset
        groups[digest].append((item, source))
    published = set()
    for digest, candidates in groups.items():
        identities = {item["photo_identity"] for item, _ in candidates}
        if len(identities) != 1 or any(
            len(booking_names[(host, number)]) != 1 for host, number, _ in identities
        ):
            print("Booking image withheld: image matches separate identities")
            continue
        name = digest + ".jpg"
        media.mkdir(parents=True, exist_ok=True)
        (media / name).write_bytes(assets[digest])
        published.add(name)
        for item, source in candidates:
            item.update(
                image=PUBLIC + "booking-photos/" + name, image_length=len(assets[digest]),
                image_placeholder=False, image_source=source,
            )
    return published


def image_markup(item):
    meta, figure = "", ""
    if item.get("image"):
        image = escape(item["image"], quote=True)
        placeholder = item.get("image_placeholder")
        label = DISCLOSURE if placeholder else "Official booking photograph"
        alt = "Illustration used in place of a booking photograph" if placeholder else label
        credit = ""
        if item.get("image_source"):
            source = escape(item["image_source"], quote=True)
            credit = f' · <a href="{source}">Official photo source</a>'
        meta = (
            f'<meta property="og:image" content="{image}">'
            '<meta property="og:image:type" content="image/jpeg">'
            f'<meta property="og:image:alt" content="{label}">'
        )
        # Relative markup also works in previews and mirrors.
        path = escape(item["image"].removeprefix(PUBLIC), quote=True)
        figure = (
            f'<figure><img src="../{path}" alt="{alt}" style="max-width:100%;height:auto">'
            f'<figcaption>{label}{credit}</figcaption></figure>'
        )
    start_meta, end_meta, start_image, end_image = MEDIA_MARKERS
    return f"{start_meta}{meta}{end_meta}", f"{start_image}{figure}{end_image}"


def retire_photos(pages, active_pages, published, placeholders):
    """Replace retired media in archived articles and remove the generated image files."""
    for page in pages.glob("*.html"):
        if page.name in active_pages:
            continue
        original = page.read_text(encoding="utf-8")
        if "booking-photos/" not in original and LEGACY_URL not in original:
            updated = original.replace(
                f'alt="{DISCLOSURE}"', 'alt="Illustration used in place of a booking photograph"'
            )
            if updated != original:
                page.write_text(updated, encoding="utf-8")
            continue
        path, _ = placeholders.select(page.stem, neutral=True)
        meta, image = image_markup({"image": PUBLIC + path, "image_placeholder": True})
        updated = original
        description_tag = '<meta property="og:description" content="'
        if description_tag + DISCLOSURE not in updated:
            updated = updated.replace(description_tag, description_tag + DISCLOSURE + " ", 1)
        for replacement, (start, end) in zip((meta, image), (MEDIA_MARKERS[:2], MEDIA_MARKERS[2:])):
            updated = re.sub(re.escape(start) + ".*?" + re.escape(end), lambda _: replacement, updated, flags=re.S)
        if updated != original:
            page.write_text(updated, encoding="utf-8")
    for path in (pages.parent / "booking-photos").glob("*.jpg"):
        if MANAGED_NAME.fullmatch(path.name) and path.name not in published:
            path.unlink()
