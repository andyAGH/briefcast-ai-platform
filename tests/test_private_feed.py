import unittest
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from unittest.mock import Mock
from xml.etree import ElementTree as ET

from briefcast.delivery.private_feed import archived_media, bounds, recent, rss, serve


class FeedTests(unittest.TestCase):
    def test_byte_ranges(self):
        for value, result in [
            ("bytes=0-1", (0, 1)),
            ("bytes=-2", (8, 9)),
            ("bytes=5-", (5, 9)),
            ("bytes=3-30", (3, 9)),
        ]:
            self.assertEqual(bounds(value, 10), result)
        for value in ("bytes=10-", "bytes=-0", "bytes=4-2", "bytes=-"):
            with self.assertRaises(ValueError):
                bounds(value, 10)

    def test_feed(self):
        row = dict(
            title="A & B",
            episode_id="demo",
            summary="example",
            duration_ms=190368,
            size_bytes=100,
            published_at="Mon, 28 Dec 2026 01:00:00 GMT",
        )
        doc = ET.fromstring(rss([row], "https://example.invalid/test"))
        self.assertEqual(doc.findtext("channel/item/title"), "A & B")
        self.assertEqual(doc.find("channel/item/enclosure").get("length"), "100")

    def test_cover(self):
        root = "https://example.invalid/media"
        doc = ET.fromstring(rss([], root))
        href = doc.find("channel/{http://www.itunes.com/dtds/podcast-1.0.dtd}image").get("href")
        self.assertEqual(href, doc.findtext("channel/image/url"))
        self.assertTrue(href.startswith(root + "/cover-") and href.endswith(".jpg"))

    def test_invalid_path(self):
        self.assertEqual(
            serve(dict(requestContext={"http": {"method": "GET"}}, rawPath="/"))["statusCode"], 404
        )


class WindowTests(unittest.TestCase):
    now = datetime(2027, 1, 3, 12, tzinfo=UTC)

    def row(self, name, age, status="private_ready"):
        return dict(
            episode_id=name,
            status=status,
            published_at=format_datetime(self.now - timedelta(seconds=age)),
        )

    def test_exact_cutoff_and_future(self):
        table = Mock()
        table.query.return_value = {
            "Items": [
                self.row("exact", 604800),
                self.row("inside", 604799),
                self.row("now", 0),
                self.row("future", -1),
                self.row("draft", 60, "draft"),
                dict(status="private_ready", published_at="bad"),
            ]
        }
        self.assertEqual([r["episode_id"] for r in recent(table, self.now)], ["now", "inside"])

    def test_database_window(self):
        from boto3.dynamodb.conditions import ConditionExpressionBuilder

        table = Mock()
        table.query.return_value = dict(Items=[])
        recent(table, self.now)
        args = table.query.call_args.kwargs
        self.assertEqual(args["IndexName"], "by-publication")
        self.assertNotIn("ConsistentRead", args)
        exp = ConditionExpressionBuilder().build_expression(args["KeyConditionExpression"], True)
        self.assertIn("BETWEEN", exp.condition_expression)
        end = int(self.now.timestamp())
        self.assertEqual(
            list(exp.attribute_value_placeholders.values()), ["technology", end - 604799, end]
        )

    def test_pages_sorted_by_publication(self):
        table = Mock()
        table.query.side_effect = [
            dict(Items=[self.row("z", 500)], LastEvaluatedKey={"episode_id": "z"}),
            dict(Items=[self.row("a", 10)]),
        ]
        self.assertEqual([r["episode_id"] for r in recent(table, self.now)], ["a", "z"])
        self.assertEqual(table.query.call_args.kwargs["ExclusiveStartKey"], {"episode_id": "z"})

    def test_archive_and_empty_feed(self):
        table = Mock()
        old = self.row("old", 900000)
        table.query.return_value = dict(Items=[old])
        self.assertEqual(recent(table, self.now), [])
        self.assertEqual(archived_media(table, "old.mp3", self.now), old)
        self.assertIsNone(archived_media(table, "../old.mp3", self.now))
        old["status"] = "draft"
        self.assertIsNone(archived_media(table, "old.mp3", self.now))

    def test_offset(self):
        table = Mock()
        row = self.row("offset", 0)
        row["published_at"] = "Sun, 03 Jan 2027 20:00:00 +0800"
        table.query.return_value = dict(Items=[row])
        self.assertEqual(recent(table, self.now), [row])
