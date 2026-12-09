"""Decorate and select reusable original artwork without calling an image service."""

from hashlib import sha256
from pathlib import Path
import re
import shutil

from PIL import Image, ImageDraw, ImageFont, ImageOps

from publication import PUBLICATION

DISCLOSURE = "AI-GENERATED PLACEHOLDER • NOT AN ACTUAL MUGSHOT."
DIRECTORY = "assets/booking-placeholders"
LEGACY_URL = "assets/booking-photo-unavailable.jpg"
ASSETS = Path(__file__).resolve().parents[1] / "assets"
SOURCE = ASSETS / "placeholder-art"
FONT = ASSETS / "fonts" / "DejaVuSans-Bold-Latin.ttf"
VARIATIONS = range(1, 6)
SENSITIVE = re.compile(
    r"\b(?:homicid\w*|murder\w*|manslaughter|kill(?:ed|ing)?|fatal\w*|death|injur\w*|"
    r"assault\w*|abuse|family violence|domestic|sex\w*|rape|stalk\w*|kidnap\w*|"
    r"harass\w*|victim|juvenile|child\w*|school|minor|robbery|armed|firearm|gun|weapon|"
    r"suicid\w*|overdos\w*|traffick\w*|exploit\w*)\b",
    re.I,
)
CATEGORIES = {
    "burglary": r"\b(?:burglary|breaking and entering)\b",
    "fraud": r"\b(?:fraud\w*|forgery|counterfeit\w*|identity theft)\b",
    "dwi": r"\b(?:dwi|dui|driving while intoxicated|driving under the influence)\b",
    "evading": r"\b(?:evad\w* (?:arrest|detention)|fleeing (?:police|an officer))\b",
    "reckless-driving": r"\breckless driving\b",
    "possession": r"\b(?:drug possession|possession of (?:a )?(?:controlled substance|marijuana|marihuana|"
                  r"cannabis|methamphetamine|drug paraphernalia)|poss cs|poss marij)\b",
    "disorderly": r"\bdisorderly conduct\b",
    "mischief": r"\b(?:criminal mischief|vandalism|reckless damage|graffiti)\b",
    "theft": r"\b(?:theft|shoplifting|larceny)\b",
}


def offense_category(reported):
    if SENSITIVE.search(reported):
        return "neutral"
    return next(
        (category for category, pattern in CATEGORIES.items() if re.search(pattern, reported, re.I)),
        "unknown",
    )


def source_name(category, variant):
    return f"{category}-{variant:02}.jpg"


def variant_for(identity):
    return int.from_bytes(sha256(identity.encode()).digest()[:8], "big") % len(VARIATIONS) + 1


class PlaceholderLibrary:
    def __init__(self, public_dir):
        self.public_dir = public_dir
        self.target = public_dir / DIRECTORY
        self.target.mkdir(parents=True, exist_ok=True)
        # Preserve the historic URL used by previously syndicated items.
        shutil.copyfile(self.asset("neutral", 1), public_dir / LEGACY_URL)

    def asset(self, category, variant):
        name = source_name(category, variant)
        source = SOURCE / name
        art_bytes = source.read_bytes()
        brand = PUBLICATION["brand"]
        revision = sha256(art_bytes + FONT.read_bytes() + (brand + DISCLOSURE).encode()).hexdigest()[:12]
        output = self.target / f"{source.stem}-{revision}.jpg"
        if not output.exists():
            with Image.open(source) as opened:
                art = ImageOps.contain(opened.convert("RGB"), (820, 405), Image.Resampling.LANCZOS)
            card = Image.new("RGB", (1200, 630), "#172332")
            card.paste(art, ((1200 - art.width) // 2, (630 - art.height) // 2 - 3))
            draw = ImageDraw.Draw(card)
            masthead = ImageFont.truetype(FONT, 38)
            if masthead.getlength(brand) > 1040:
                masthead = ImageFont.truetype(FONT, max(12, int(38 * 1040 / masthead.getlength(brand))))
            before, after = DISCLOSURE.split(" • ", 1)
            draw.text((600, 49), brand, font=masthead, fill="white", anchor="mm")
            draw.text(
                (600, 546), before + " •",
                font=ImageFont.truetype(FONT, 29), fill="#ffc870", anchor="mm",
            )
            draw.text(
                (600, 592), after,
                font=ImageFont.truetype(FONT, 34), fill="white", anchor="mm",
            )
            card.save(output, "JPEG", quality=88, optimize=True)
        return output

    def select(self, identity, reported="", *, neutral=False):
        category = "neutral" if neutral else offense_category(reported)
        output = self.asset(category, variant_for(identity))
        return output.relative_to(self.public_dir).as_posix(), output.stat().st_size
