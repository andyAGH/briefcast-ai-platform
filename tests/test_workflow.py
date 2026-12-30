import unittest
from unittest.mock import MagicMock

from briefcast.pipeline.workflow import advance, claim, freeze
from briefcast.ranking.embed import digest
from ops.deploy import definition


class Pilot(unittest.TestCase):
    def test_preview(self):
        table = MagicMock()
        self.assertEqual(claim(table, {}, "", "")["state"], "preview")
        table.put_item.assert_not_called()
        with self.assertRaises(ValueError):
            claim(table, {"mode": "publish"}, "", "")

    def test_day(self):
        table = MagicMock()
        run = claim(table, {"mode": "daily"}, "2026-12-31T16:00:00Z", "exec")
        self.assertEqual(run["edition"], "technology/2027-01-01")
        self.assertEqual(
            table.put_item.call_args.kwargs["ConditionExpression"], "attribute_not_exists(edition)"
        )

    def test_cases(self):
        for case, expected in [
            ("normal", "skipped"),
            ("partial", "incomplete"),
            ("quiet", "skipped"),
        ]:
            run = claim(
                MagicMock(), dict(mode="fixture", case=case), "2026-12-31T16:00:00Z", "exec"
            )
            self.assertEqual(advance(run, None), expected)

    def test_batch(self):
        articles = MagicMock()
        articles.query.side_effect = [
            dict(
                Items=[dict(article_id="b", title="B", published_at="2026-12-30T01:00:00Z")],
                LastEvaluatedKey={"k": 1},
            ),
            dict(Items=[dict(article_id="a", title="A", published_at="2026-12-30T01:00:00Z")]),
        ]
        run = dict(
            mode="daily",
            crawl=dict(
                status="ok", article_ids=["b", "a"], unique=2, end_utc="2026-12-30T01:00:00Z"
            ),
        )
        self.assertEqual(advance(run, articles), "ready")
        self.assertEqual(run["batch"]["snapshot"], digest([("a", "A"), ("b", "B")]))
        run["report"] = dict(snapshot="wrong", state="proposed")
        self.assertEqual(advance(run, articles), "failed")
        run["report"]["snapshot"] = run["batch"]["snapshot"]
        self.assertEqual(advance(run, articles), "skipped")

    def test_resurfaced_urls_are_excluded_before_fingerprint(self):
        table = MagicMock()
        times = ["2026-12-29T01:00:00Z", "2026-12-29T01:00:01Z", "2026-12-30T01:00:01Z"]
        table.query.return_value = dict(
            Items=[
                dict(article_id=str(i), title="demo", published_at=t) for i, t in enumerate(times)
            ]
        )
        crawl = dict(article_ids=["0", "1", "2"], unique=3, end_utc="2026-12-30T01:00:00Z")
        batch = freeze(crawl, table)
        self.assertEqual(batch["article_ids"], ["1"])
        self.assertEqual(batch["snapshot"], digest([("1", "demo")]))
        self.assertIsNone(freeze(dict(crawl, article_ids=["0"], unique=1), table))
        with self.assertRaisesRegex(ValueError, "Missing stored"):
            freeze(dict(crawl, article_ids=["absent"], unique=1), table)

    def test_guard(self):
        with self.assertRaises(ValueError):
            freeze(dict(article_ids=["a", "a"], unique=2), None)
        allowed = ("coordinate", "ingest", "embed", "review", "revision", "autonomy", "release")
        graph = definition({k: k for k in allowed})["States"]
        self.assertNotIn("ApprovalRequired", graph)
        self.assertEqual(graph["VerifyAndRevise"]["Next"], "ResearchAndScript")
        self.assertEqual(graph["ReleaseComplete"]["Type"], "Succeed")
        self.assertEqual(graph["Preview"]["Parameters"], {"action": "preview"})
        self.assertEqual(graph["Outcome"]["Default"], "Stopped")
