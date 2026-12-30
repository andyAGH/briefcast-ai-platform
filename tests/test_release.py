import unittest
from unittest.mock import Mock, patch

from briefcast.delivery.release import checked_script, digest, publish
from briefcast.sources.rights import reference_matches


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.batch = dict(article_ids=["a", "b"])
        text = "word " * 75
        self.ep = dict(
            state="verified",
            gate="12E",
            reason="passed",
            ids=[0, 1],
            paragraphs=[dict(ids=[i % 2], text=text) for i in range(6)],
            audit=[dict(supported=True, number=i + 1) for i in range(6)],
            evidence=[dict(id=i, article_id=k, origin="Demo") for i, k in enumerate(["a", "b"])],
            title="Demo",
            sha256=digest("\n\n".join([text] * 6).encode()),
        )

    def test_changed_script(self):
        self.ep["paragraphs"][0]["text"] += "new text"
        with self.assertRaises(ValueError):
            checked_script(self.ep, self.batch)

    def test_failed_check(self):
        self.ep["audit"][2]["supported"] = False
        with self.assertRaises(ValueError):
            checked_script(self.ep, self.batch)

    def test_reference(self):
        html = "<s>Old</s><p>New date</p><script>Old</script>"
        self.assertTrue(reference_matches(html, ["New date"]))
        self.assertFalse(reference_matches(html, ["Old"]))

    @patch("briefcast.delivery.release.render", return_value=(b"demo", 205000))
    def test_repeat(self, render):
        table, store = Mock(), Mock()
        body = Mock()
        body.read.return_value = b"demo"
        store.get_object.return_value = dict(ContentType="audio/mpeg", Body=body)
        args = (self.ep, self.batch, "2026-12-29", table, store, Mock(), "bucket", [])
        self.assertEqual(publish(*args)["state"], "published")
        self.assertEqual(publish(*args)["state"], "unchanged")
        render.assert_called_once()
        table.put_item.assert_called_once()
        from email.utils import parsedate_to_datetime

        row = table.put_item.call_args.kwargs["Item"]
        self.assertEqual(
            row["published_epoch"], int(parsedate_to_datetime(row["published_at"]).timestamp())
        )

    @patch("briefcast.delivery.release.render", return_value=(b"demo", 205000))
    def test_bad_readback(self, render):
        table, store = Mock(), Mock()
        store.get_object.return_value = dict(
            ContentType="audio/mpeg", Body=Mock(read=Mock(return_value=b"wrong"))
        )
        with self.assertRaises(ValueError):
            publish(self.ep, self.batch, "2026-12-29", table, store, Mock(), "bucket", [])
        table.put_item.assert_not_called()
