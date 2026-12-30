import unittest
from datetime import UTC, datetime

from tools.preferences import rank


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.end = datetime.now(UTC)
        self.rows = [
            dict(
                title="unknown",
                published=str(self.end),
                source="test",
                vector=[int(i == j) for j in range(6)],
            )
            for i in range(6)
        ]

    def test_text_independent(self):
        before = rank(self.rows, self.end, [[1, 0, 0, 0, 0, 0]])
        self.rows[0]["title"] = "price cut Nvidia iPhone breach"
        self.assertEqual(before, rank(self.rows, self.end, [[1, 0, 0, 0, 0, 0]]))

    def test_preferences_change_lead(self):
        for i in [0, 4]:
            chosen, groups = rank(self.rows, self.end, [self.rows[i]["vector"]])
            self.assertEqual(chosen[0]["ids"], [i])
            self.assertEqual(len(groups), 6)
            self.assertEqual(len(chosen), 4)
            self.assertIn("discovery", chosen[-1])

    def test_quiet(self):
        self.assertEqual(rank([], self.end, [[1]]), ([], []))
