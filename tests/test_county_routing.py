import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from publication import county_entries, PUBLICATION

class CountyRoutingTests(unittest.TestCase):
    def test_multi_county_agency_is_not_duplicated(self):
        agency = next(a for a, counties in PUBLICATION["agency_coverage"].items() if len(counties)>1)
        for county in PUBLICATION["agency_coverage"][agency]:
            self.assertEqual(list(county_entries([{"agency": agency}], county)), [])
    def test_explicit_county(self):
        row = {"county": "Coryell"}
        self.assertEqual(list(county_entries([row], "Coryell")), [row])
        self.assertEqual(list(county_entries([row], "Bell")), [])
