import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from briefcast.sources import daily
from briefcast.sources import ingestion as ing


@patch.dict(
    ing.SOURCES,
    {
        "9to5Google": "https://news.invalid/feed",
        "NIST": "https://science.invalid/feed",
        "MacRumors": "https://feeds.invalid/rss",
    },
    clear=True,
)
@patch.dict(ing.HOSTS, {"MacRumors": "publisher.invalid"}, clear=True)
class IngestionTests(unittest.TestCase):
    def test_selection(self):
        item = "<item><title>News</title><link>https://news.invalid/story#one</link><pubDate>Mon, 28 Dec 2026 01:00:00 GMT</pubDate></item>"
        body = (
            "<rss><channel>"
            + item
            + item.replace("#one", "#two")
            + item.replace("news.invalid", "outside.invalid")
            + item.replace("Mon, 28", "bad")
            + "</channel></rss>"
        )
        articles, rejected = daily.parse("9to5Google", body.encode())
        self.assertEqual(rejected, 1)
        rows = list(ing.select(articles, "9to5Google", datetime(2026, 12, 28, 2, tzinfo=UTC)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["feed_url"], ing.SOURCES["9to5Google"])
        for day in (27, 29):
            self.assertFalse(
                list(ing.select(articles, "9to5Google", datetime(2026, 12, day, 1, tzinfo=UTC)))
            )

    def test_redirect_and_timeout(self):
        self.assertIsNone(daily.NoRedirect().redirect_request(None))
        with patch.object(daily.socket, "getaddrinfo", side_effect=TimeoutError):
            self.assertEqual(daily.fetch("NIST", ing.SOURCES)[1]["error"], "TimeoutError")

    def test_publisher_hosts(self):
        from datetime import timedelta

        now = datetime.now(UTC)
        links = ["https://publisher.invalid/1", "https://outside.invalid/2"]
        items = [daily.Article("MacRumors", "Title", link, now) for link in links]
        self.assertEqual([r["url"] for r in ing.select(items, "MacRumors", now)], links[:1])
        self.assertEqual(list(ing.select(items, "MacRumors", now + timedelta(days=1))), [])
        self.assertTrue({"WIRED", "Ars"}.isdisjoint(ing.SOURCES))
