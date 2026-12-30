import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from briefcast.delivery.audio_tools import chunks, frames
from briefcast.manual.research_stage import verify
from briefcast.ranking.embed import digest
from briefcast.sources.ingestion import SOURCES


class EditionTests(unittest.TestCase):
    def test_chunks(self):
        parts = chunks("One & two?\n\n" + "word " * 400 + "\n\n" + "word " * 400)
        self.assertEqual(len(parts), 2)
        self.assertIn("&", "".join(ET.fromstring(parts[0]).itertext()))

    def test_audio(self):
        frame = bytes.fromhex("fff384c0") + bytes(188)
        self.assertEqual(frames(frame)[1], 24)
        with self.assertRaises(ValueError):
            frames(frame[:-1])

    @patch.dict(SOURCES, {"EFF": "https://publisher.invalid/feed"}, clear=True)
    def test_evidence(self):
        row = dict(article_id="x", source="EFF", title="Hello", url="test", feed_url=SOURCES["EFF"])
        packet = dict(
            article_ids=["x"],
            blocked=[],
            snapshot=digest([("x", "Hello")]),
            episodes=[dict(ids=[0], facts=[dict(url="test", origin="EFF")])],
        )
        result = verify([row], packet, lambda s: ([], {}))
        self.assertEqual(result[0]["checks"][0]["state"], "archive_only")
        packet["blocked"] = [0]
        with self.assertRaises(ValueError):
            verify([row], packet, lambda s: ([], {}))
