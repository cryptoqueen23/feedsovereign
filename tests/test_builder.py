import unittest,sys
from pathlib import Path
from xml.etree import ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from build_feeds import plain,summary,link,rss
class Tests(unittest.TestCase):
    def test_plain(self):self.assertEqual(plain("<p>Hello <b>world</b></p>"),"Hello world")
    def test_links(self):self.assertIsNone(link("javascript:alert(1)","https://example.org"))
    def test_xml(self):
        raw=rss("Example","https://example.org",[dict(title="A & B",url="https://example.org/a",summary="Hello")])
        self.assertEqual(ET.fromstring(raw).find("./channel/item/title").text,"A & B")
    def test_original_source_does_not_replace_article_url_or_guid(self):
        article = "https://example.org/incidents/123.html"
        bulletin = "https://city.example.org/bulletin.pdf"
        raw = rss("Example", "https://example.org", [
            dict(title="Arrest reported", url=article, guid=bulletin + "#report-123",
                 summary="Official report", bulletin_source=bulletin)
        ])
        item = ET.fromstring(raw).find("./channel/item")
        self.assertEqual(item.findtext("link"), article)
        self.assertEqual(item.findtext("guid"), bulletin + "#report-123")
        self.assertEqual(item.findtext("{http://purl.org/dc/elements/1.1/}source"), bulletin)

if __name__=="__main__":unittest.main()
