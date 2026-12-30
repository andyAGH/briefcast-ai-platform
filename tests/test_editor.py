import unittest

from tools.editor import audit, validate


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.doc = dict(
            episodes=[
                dict(
                    title="title",
                    angle="angle",
                    events=[dict(label="event", ids=[i]), dict(label="second", ids=[i + 1])],
                )
                for i in (0, 2, 4)
            ]
        )

    def test_valid(self):
        self.assertEqual(validate(self.doc, 6), set(range(6)))

    def test_reject_bad_evidence(self):
        for value in (True, 1, -1, 6, "3"):
            self.doc["episodes"][0]["events"][0]["ids"] = [value]
            with self.assertRaises(ValueError):
                validate(self.doc, 6)

    def test_collapsed_events(self):
        self.doc["episodes"][0]["events"].pop()
        with self.assertRaises(ValueError):
            validate(self.doc, 6)

    def test_review_flags(self):
        records = [dict(source=s, vector=[1, 0]) for s in "ABCCDD"]
        flags = audit(self.doc, records)
        self.assertEqual(
            [f["issue"] for f in flags],
            ["possible duplicate", "single publisher", "single publisher"],
        )
