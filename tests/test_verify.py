import unittest
from unittest.mock import Mock

from briefcast.editorial.verify import assess, bind, parse_checks, verify


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.packet = dict(
            evidence=[[0, "A", "Chip exports", None], [1, "B", "Laptop release", None]],
            proposals=[dict(title="Trade?", ids=[1], why="Article 1 reports chip exports.")],
            blocked=[0],
        )
        self.check = dict(id=1, verdict="supported", relevant=True, reason="test")

    def test_neighbour_cannot_supply_evidence(self):
        citation = bind(self.packet)[0]["citations"][0]
        self.assertEqual(citation["headline"], "Laptop release")
        self.assertNotIn("Chip exports", str(citation))

    def test_wrong_number(self):
        self.packet["proposals"][0]["why"] = "Article 0 reports chip exports."
        with self.assertRaises(ValueError):
            bind(self.packet)

    def test_missing_duplicate_or_wrong_id(self):
        for checks in ([], [self.check] * 2, [dict(self.check, id=0)], [dict(self.check, id=True)]):
            with self.assertRaises(ValueError):
                assess(self.packet, dict(checks=checks))

    def test_hold(self):
        for change in (dict(relevant=False), dict(verdict="partial"), dict(verdict="mismatch")):
            self.assertEqual(
                assess(self.packet, dict(checks=[dict(self.check, **change)])), ["hold"]
            )

    def test_invalid_output(self):
        client = Mock()
        client.converse.return_value = dict(
            usage=dict(inputTokens=100, outputTokens=10),
            stopReason="end_turn",
            output=dict(message=dict(content=[dict(text="{}")])),
        )
        result = verify(client, "120b", self.packet)
        self.assertEqual(result["state"], "needs_review")
        self.assertAlmostEqual(result["usd"], 0.0000251)

    def test_episode_reports(self):
        text = '{"checks":[{"id":2}]} {"checks":[{"id":3}]}'
        self.assertEqual(parse_checks(text)["checks"], [{"id": 2}, {"id": 3}])
        with self.assertRaises(ValueError):
            parse_checks(text + " unrelated")
