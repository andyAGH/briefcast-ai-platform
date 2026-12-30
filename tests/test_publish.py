from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock

from briefcast.manual.publish import publish, verify


class PublishTests(TestCase):
    def test_atomic(self):
        db, storage = Mock(), Mock()
        db.get_item.return_value = {}
        storage.get_object.side_effect = lambda **kw: dict(
            Body=BytesIO(b"a"), ContentType="audio/mpeg"
        )
        rows = [
            dict(
                feed_id="technology",
                episode_id=str(i),
                size_bytes=1,
                sha256=sha256(b"a").hexdigest(),
                audio_key=str(i),
            )
            for i in range(4)
        ]
        plan = dict(rows=rows, bucket="example", prefix="draft/")
        self.assertEqual(publish(plan, storage, db)["published"], 4)
        writes = db.transact_write_items.call_args.kwargs["TransactItems"]
        self.assertEqual(len(writes), 4)
        for write in writes:
            self.assertIn("N", write["Put"]["Item"]["published_epoch"])
        db.get_item.side_effect = [dict(Item=w["Put"]["Item"]) for w in writes]
        self.assertEqual(publish(plan, storage, db)["unchanged"], 4)
        db.transact_write_items.assert_called_once()
        with self.assertRaises(ValueError):
            verify(b"b", rows[0])

    def test_collision(self):
        db = Mock()
        db.get_item.return_value = {"Item": {"episode_id": {"S": "other"}}}
        with self.assertRaises(ValueError):
            publish(dict(bucket="b", rows=[dict(feed_id="technology", episode_id="1")]), Mock(), db)
        db.transact_write_items.assert_not_called()
