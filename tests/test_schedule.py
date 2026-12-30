import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock

from ops.schedule import configure


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock(region_name="ap-south-1")
        self.client = self.session.client.return_value
        self.client.get_caller_identity.return_value = {"Account": "demo"}
        target = dict(
            Arn="arn:aws:states:ap-south-1:demo:stateMachine:briefcast-technology-daily",
            Input='{"mode":"daily"}',
        )
        self.job = dict(
            State="DISABLED",
            ScheduleExpression="cron(0 6 * * ? *)",
            ScheduleExpressionTimezone="Asia/Singapore",
            Target=target,
        )
        self.client.get_schedule.return_value = self.job
        self.client.describe_state_machine.return_value = dict(
            status="ACTIVE", definition="NarrateAndPublish"
        )
        self.table = self.session.resource.return_value.Table.return_value

    def test_no_cutover_during_backfill(self):
        self.table.global_secondary_indexes = [
            dict(IndexName="by-publication", IndexStatus="CREATING")
        ]
        with self.assertRaises(ValueError):
            configure(self.session, "ENABLED")
        self.client.update_schedule.assert_not_called()

    def test_keep_existing_target(self):
        self.table.global_secondary_indexes = [
            dict(IndexName="by-publication", IndexStatus="ACTIVE")
        ]
        self.client.get_schedule.side_effect = [self.job, dict(self.job, State="ENABLED")]
        with redirect_stdout(StringIO()):
            configure(self.session, "ENABLED", "06:00")
        self.assertEqual(self.client.update_schedule.call_args.kwargs["Target"], self.job["Target"])

    def test_reject_unexpected_target(self):
        self.job["Target"]["Input"] = '{"mode":"preview"}'
        with self.assertRaises(ValueError):
            configure(self.session, "ENABLED")
        self.client.update_schedule.assert_not_called()
