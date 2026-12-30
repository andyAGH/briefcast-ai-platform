import unittest
from unittest.mock import patch

from briefcast.editorial.models import MODELS
from briefcast.editorial.revision import apply_changes, fixture, handler, loop
from briefcast.editorial.verify import request_data


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.packet = dict(
            evidence=[[i, "Test", "Demo", None] for i in range(5)],
            blocked=[4],
            proposals=[
                dict(
                    ids=[0, 1],
                    title="First?",
                    check="Check?",
                    why="Article 0 Demo. Article 1 Demo.",
                ),
                dict(
                    ids=[2, 3],
                    title="Second?",
                    check="Check?",
                    why="Article 2 Demo. Article 3 Demo.",
                ),
            ],
        )

    def test_cap(self):
        result = fixture()
        self.assertEqual(len(result["rounds"]), 2)
        self.assertEqual(result["decisions"], ["hold"])

    def test_no_revision_for_supported(self):
        prior = dict(
            model=MODELS["120b"][0],
            state="checked",
            fingerprint=request_data(self.packet)[1],
            checks=[
                dict(id=i, verdict="supported", relevant=True, reason="Demo") for i in range(4)
            ],
        )
        with patch("briefcast.editorial.revision.revise") as revise:
            result = loop(None, self.packet, prior)
            revise.assert_not_called()
            self.assertEqual(result["decisions"], ["research", "research"])

    def test_singleton_does_not_block_other_episode(self):
        edits = [
            dict(slot=1, claims=[dict(id=0, claim="Demo")]),
            dict(
                slot=2,
                title="Better?",
                check="Check?",
                claims=[dict(id=i, claim="Demo") for i in [2, 3]],
            ),
        ]
        packet, changed = apply_changes(self.packet, [0, 1], edits)
        self.assertEqual(changed, [1])
        self.assertEqual(packet["proposals"][0], self.packet["proposals"][0])

    def test_blocked_and_duplicate(self):
        for forbidden in (2, 4):
            edit = dict(
                slot=1,
                title="New?",
                check="Check?",
                claims=[dict(id=i, claim="Demo") for i in [0, forbidden]],
            )
            with self.assertRaises(ValueError):
                apply_changes(self.packet, [0], [edit])

    def test_empty_skips_inference(self):
        report = dict(state="empty")
        self.assertEqual(handler(dict(mode="daily", report=report), None), report)
