import unittest
from unittest.mock import patch

from briefcast.editorial.review import checked
from briefcast.sources.ingestion import SOURCES
from tools.batch import manifest


class DailyBatchTests(unittest.TestCase):
    @patch.dict(SOURCES, {"EFF": "https://publisher.invalid/feed"}, clear=True)
    def test_rotating_feed(self):
        rows = [
            dict(
                source="EFF",
                feed_url=SOURCES["EFF"],
                published_at="2026-12-28T00:10:00Z",
                article_id=str(i),
                title="test",
            )
            for i in range(73)
        ]
        for n in (0, 1, 29, 72):
            data = dict(
                unique=n, end_utc="2026-12-28T01:00:00Z", article_ids=[str(i) for i in range(n)]
            )
            self.assertEqual(len(manifest(data, rows)["article_ids"]), n)
        data["article_ids"][0] = "1"
        with self.assertRaises(ValueError):
            manifest(data, rows)

    def test_dynamic_review(self):
        def answer():
            return dict(
                episodes=[dict(title="test", why=["one", "two"], ids=[1, 71], check="test")],
                held="history",
            )

        checked(answer(), [15], 72)
        for blocked, count in [([71], 72), ([], 71)]:
            with self.assertRaises(ValueError):
                checked(answer(), blocked, count)
