import unittest
from datetime import UTC, datetime

from briefcast.ranking.semantic import cluster


class SemanticTests(unittest.TestCase):
    def test_pairs_and_singleton(self):
        now = datetime.now(UTC)
        rows = [
            dict(
                article_id=str(i),
                title="same",
                source=str(i),
                url="https://example.invalid",
                published_at=now.isoformat(),
            )
            for i in range(5)
        ]
        result = cluster(rows, [[1, 0], [1, 0], [0, 1], [0, 1], [-1, 0]], [[0, 1]], now)
        self.assertEqual(result["comparisons"], 10)
        self.assertEqual([g["ids"] for g in result["shortlist"]], [[2, 3], [0, 1]])
        self.assertEqual(sorted(i for g in result["groups"] for i in g["ids"]), list(range(5)))
