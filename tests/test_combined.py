import unittest

from tools.combined import compare, inputs, measure


class CombinedTests(unittest.TestCase):
    def test_snapshot_mismatch(self):
        with self.assertRaisesRegex(ValueError, "Snapshot mismatch"):
            inputs(b"{}", {"snapshot": "wrong"}, {})

    def test_publisher_count(self):
        rows = [dict(source=s) for s in "ABAC"]
        self.assertEqual(measure([[0, 1], [2], [3]], rows), dict(links=4, publishers=3, multi=1))

    def test_comparison(self):
        rows = [dict(source=s, vector=[1, 0]) for s in "AABBCDEF"]
        review = dict(
            episodes=[
                dict(
                    title="Theme",
                    angle="Context",
                    events=[dict(label="First", ids=[i]), dict(label="Second", ids=[i + 1])],
                )
                for i in (0, 2, 4)
            ]
        )
        semantic = dict(episodes=[dict(ids=[0, 1, 7])])
        report = compare(review, semantic, review, rows, [[0, 2], [4, 6]])
        self.assertEqual(report["metrics"]["semantic"]["added"], [2, 3, 4, 5])
        self.assertEqual(report["metrics"]["semantic"]["dropped"], [7])
        self.assertEqual(report["metrics"]["independent"]["shared"], list(range(6)))
        self.assertEqual(sum(f["issue"].startswith("split") for f in report["flags"]), 2)

    def test_event_pairs(self):
        rows = [dict(source=s, vector=[1, 0]) for s in "ABACCCC"]
        review = dict(
            episodes=[
                dict(
                    title="Theme",
                    angle="Context",
                    events=[dict(label="First", ids=a), dict(label="Second", ids=b)],
                )
                for a, b in [([0, 1], [2]), ([3], [4]), ([5], [6])]
            ]
        )
        report = compare(review, dict(episodes=[]), review, rows, [[0, 1]])
        self.assertFalse(any(f["issue"].startswith("split") for f in report["flags"]))
