import unittest
from datetime import UTC, datetime, timedelta

from briefcast.preview.draft import cluster, similar
from briefcast.sources.daily import Article, parse


class DailyTests(unittest.TestCase):
    end = datetime(2026, 12, 28, tzinfo=UTC)

    def item(self, title, key, hours=1):
        return Article(
            "Test", title, "https://example.invalid/" + key, self.end - timedelta(hours=hours)
        )

    def test_window_and_duplicates(self):
        rows = [
            self.item("Gmail changes", "a", 0),
            self.item("Apple Pay", "b"),
            self.item("WhatsApp", "c", 24),
            self.item("Google Maps", "d", -1),
        ]
        self.assertEqual(len(cluster(rows + rows, self.end)["Everyday apps"]), 2)

    def test_events(self):
        a = self.item("Vodafone breach", "1")
        b = self.item("Vodafone cyberattack", "2")
        c = self.item("Rogers breach", "3")
        self.assertTrue(similar(a, b))
        self.assertFalse(similar(a, c))
        self.assertFalse(cluster([a, b], self.end))
        self.assertEqual(len(cluster([a, b, c], self.end)["Customer data"]), 2)

    def test_two_projects(self):
        self.assertFalse(
            similar(
                self.item("PS5 DisplayPort output", "a"), self.item("PS5 Windows benchmark", "b")
            )
        )

    def test_rss(self):
        body = b"""<rss><channel><item/><item><title>Demo</title>
        <link>https://example.invalid/demo</link><pubDate>Mon, 28 Dec 2026 08:00:00 +0800</pubDate>
        </item></channel></rss>"""
        articles, rejected = parse("test", body)
        self.assertEqual((articles[0].published, rejected), (self.end, 1))
