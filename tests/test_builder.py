import unittest,sys
from unittest.mock import Mock, patch
import requests
from pathlib import Path
from xml.etree import ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from build_feeds import fetch, plain, summary, link, record_health, rss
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

    @patch("build_feeds.sleep")
    @patch("build_feeds.requests.get")
    def test_timeout_is_retried(self, get, pause):
        response = Mock(content=b"<rss/>")
        get.side_effect = [requests.ConnectTimeout(), response]
        self.assertIs(fetch("https://example.org/rss"), response)
        self.assertEqual(get.call_count, 2)
        pause.assert_called_once()

    @patch("build_feeds.sleep")
    @patch("build_feeds.requests.get")
    def test_access_denial_is_not_retried(self, get, pause):
        response = requests.Response()
        response.status_code = 403
        get.return_value = response
        with self.assertRaises(requests.HTTPError):
            fetch("https://example.org/rss")
        get.assert_called_once()
        pause.assert_not_called()

    def test_health_distinguishes_failure_from_empty_and_recovery(self):
        rows = record_health([
            dict(slug="retained", status="error", checked="today", count=2),
            dict(slug="empty", status="no_items", checked="today", count=0),
            dict(slug="recovered", status="ok", checked="today", count=1),
        ], [
            dict(slug="retained", status="ok", checked="yesterday"),
            dict(slug="recovered", status="error", checked="yesterday"),
        ])
        self.assertTrue(rows[0]["retained"])
        self.assertEqual(rows[0]["last_successful_check"], "yesterday")
        for row in rows[1:]:
            self.assertFalse(row["retained"])
            self.assertEqual(row["last_successful_check"], "today")

if __name__=="__main__":unittest.main()
