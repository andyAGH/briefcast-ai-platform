import unittest
from datetime import UTC, datetime, timedelta

from briefcast.sources.daily import Article
from tools.hybrid import rank


class EditorialTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 28, tzinfo=UTC)
        self.rows = [
            Article(s, "Android update", str(i), self.now - timedelta(hours=i))
            for i, s in enumerate("AAAB")
        ]
        self.scores = [[0.1] * 4 for _ in self.rows]

    def test_diversity(self):
        items = rank(self.rows, self.scores, self.now)["Apps and devices"]
        self.assertEqual([e["ids"] for e in items if e["selected"]], [[0], [1], [3]])
        self.assertTrue(items[3]["diversity_pick"])
        self.assertEqual(len({i for e in items for i in e["ids"]}), 4)

    def test_score_gap(self):
        self.rows[-1] = Article("B", "Android update", "3", self.now - timedelta(hours=20))
        self.assertFalse(rank(self.rows, self.scores, self.now)["Apps and devices"][-1]["selected"])

    def test_duplicate_evidence(self):
        scores = [[0.9] * 4 for _ in self.rows]
        items = rank(self.rows, scores, self.now)["Apps and devices"]
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["points"][3], 15)

    def test_quiet(self):
        self.assertFalse(
            rank(self.rows[:1], self.scores, self.now)["Apps and devices"][0]["selected"]
        )
        self.assertEqual(rank(self.rows, self.scores, self.now + timedelta(days=1)), {})
