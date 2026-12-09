import sys
from datetime import datetime, timezone
from pathlib import Path
import unittest

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_arrests import read_austin_release, read_travis_release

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
