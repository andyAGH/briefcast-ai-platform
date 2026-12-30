import io
import json
import unittest
from unittest.mock import Mock, patch

from briefcast.ranking import embed as e


class EmbeddingTests(unittest.TestCase):
    def test_cache(self):
        table, runtime = Mock(), Mock()
        table.get_item.return_value = {}
        runtime.invoke_model.return_value = {
            "body": io.BytesIO(
                json.dumps(dict(embedding=[1] + [0] * 1023, inputTextTokenCount=2)).encode()
            )
        }
        rows = [dict(article_id="1", title="test", source="EFF")]
        self.assertEqual(e.save(rows, table, runtime)["created"], 1)
        item = table.put_item.call_args.kwargs["Item"]
        self.assertEqual(len(item["vector"]), 4096)
        table.get_item.return_value = {"Item": item}
        self.assertEqual(e.save(rows, table, runtime)["reused"], 1)
        runtime.invoke_model.assert_called_once()
        with self.assertRaises(ValueError):
            e.decode(bytes(4096))

    @patch.dict(e.SOURCES, {"EFF": "https://publisher.invalid/feed"}, clear=True)
    def test_snapshot(self):
        event = dict(end_utc="2026-12-28T12:00:00Z", snapshot=e.digest([("1", "test")]))
        row = dict(
            source="EFF",
            feed_url=e.SOURCES["EFF"],
            article_id="1",
            title="test",
            published_at="2026-12-28T01:00:00Z",
        )
        self.assertEqual(e.select([row, dict(row, source="WIRED")], event), [row])
        with self.assertRaises(ValueError):
            e.select([dict(row, title="changed")], event)
