import unittest
from unittest.mock import patch

from briefcast.editorial.autonomy import narration, passes, process
from briefcast.pipeline.workflow import advance
from briefcast.sources.rights import licensed_items


class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.draft = dict(paragraphs=[dict(text="word " * 80, ids=[i % 2]) for i in range(6)])
        self.audit = dict(
            coherent=True,
            checks=[dict(number=i + 1, supported=True, reason="Grounded") for i in range(6)],
        )
        self.rows = [dict(article_id=str(i), title="Demo", source="Test") for i in range(4)]
        self.notes = {
            str(i): dict(title="Demo", note="Fact", origin="Test", url="test") for i in range(4)
        }
        self.ed = dict(
            proposals=[dict(ids=[0, 1], title="Demo?", check="Check?")], decisions=["research"]
        )

    def test_missing_evidence(self):
        with patch("briefcast.editorial.autonomy.ask", return_value=dict(coherent=True)) as ask:
            result = process(None, self.ed, self.rows, {}, [])
            self.assertEqual(result["episodes"][0]["reason"], "insufficient_evidence")
            self.assertEqual(ask.call_count, 1)

    def test_wrong_citation(self):
        self.draft["paragraphs"][0]["ids"] = [42]
        with self.assertRaises(ValueError):
            narration(self.draft, [0, 1])

    def test_one_bad_paragraph(self):
        self.assertTrue(passes(self.audit, 6))
        self.audit["checks"][2]["supported"] = False
        self.assertFalse(passes(self.audit, 6))
        self.assertFalse(passes(self.audit, 7))

    def test_failed_sibling(self):
        self.ed["proposals"].insert(0, dict(ids=[2, 3], title="Invalid?", check="Check?"))
        self.ed["decisions"].append("research")
        with patch(
            "briefcast.editorial.autonomy.ask",
            side_effect=[ValueError(), dict(coherent=True, focus="Demo"), self.draft, self.audit],
        ):
            scripts = process(None, self.ed, self.rows, self.notes, [])
        self.assertEqual([e["state"] for e in scripts["episodes"]], ["skipped", "verified"])
        result = advance(
            dict(batch=dict(snapshot="x"), report=dict(snapshot="x", scripts=scripts)), None
        )
        self.assertEqual(result, "scripts_ready")

    def test_hold(self):
        self.ed["decisions"] = ["hold"]
        with patch("briefcast.editorial.autonomy.ask") as ask:
            process(None, self.ed, self.rows, self.notes, [])
            ask.assert_not_called()

    def test_no_spoken_source_numbers(self):
        self.draft["paragraphs"][0]["text"] += "Sources 0, 1."
        self.assertNotIn("Sources", narration(self.draft, [0, 1]))

    def test_licence_must_be_per_item(self):
        licence = "<cc:license>https://creativecommons.org/licenses/by/4.0/</cc:license>"
        rss = (
            '<rss xmlns:cc="urn:cc"><channel>'
            + licence
            + "<item><title>Test</title><description>"
            + "demo " * 85
            + "</description></item></channel></rss>"
        )
        self.assertFalse(list(licensed_items(rss.encode())))
        self.assertEqual(
            len(list(licensed_items(rss.replace("<item>", "<item>" + licence).encode()))), 1
        )

    def test_failed_correction_skips(self):
        self.audit["checks"][0]["supported"] = False
        with patch(
            "briefcast.editorial.autonomy.ask",
            side_effect=[dict(coherent=True), self.draft, self.audit, self.draft, self.audit],
        ) as ask:
            result = process(None, self.ed, self.rows, self.notes, [])
        self.assertEqual(ask.call_count, 5)
        self.assertEqual(result["episodes"][0]["state"], "skipped")
        self.assertNotIn("paragraphs", result["episodes"][0])
