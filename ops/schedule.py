"""Operate the existing schedule without changing its target or creating duplicates."""

import argparse
import json

import boto3


def configure(session, state=None, clock=None):
    if session.region_name != "ap-south-1":
        raise ValueError("Check profile region")
    scheduler = session.client("scheduler")
    name = "briefcast-technology-daily"
    config = scheduler.get_schedule(Name=name)
    target = config["Target"]
    account = session.client("sts").get_caller_identity()["Account"]
    machine = f"arn:aws:states:ap-south-1:{account}:stateMachine:{name}"
    if target["Arn"] != machine or json.loads(target["Input"]) != {"mode": "daily"}:
        raise ValueError("Unexpected workflow target")
    if state:
        expression = config["ScheduleExpression"]
        if clock:
            hour, minute = map(int, clock.split(":"))
            if not (0 <= hour < 24 and 0 <= minute < 60):
                raise ValueError("Invalid time")
            expression = f"cron({minute} {hour} * * ? *)"
        if state == "ENABLED":
            table = session.resource("dynamodb").Table("briefcast-episodes")
            if not any(
                i["IndexName"] == "by-publication" and i["IndexStatus"] == "ACTIVE"
                for i in table.global_secondary_indexes or []
            ):
                raise ValueError("Publication index is not ready")
            sf = session.client("stepfunctions")
            workflow = sf.describe_state_machine(stateMachineArn=machine)
            if workflow["status"] != "ACTIVE" or "NarrateAndPublish" not in workflow["definition"]:
                raise ValueError("Check deployed workflow")
        scheduler.update_schedule(
            Name=name,
            State=state,
            ScheduleExpression=expression,
            ScheduleExpressionTimezone="Asia/Singapore",
            FlexibleTimeWindow={"Mode": "OFF"},
            Target=target,
        )
        config = scheduler.get_schedule(Name=name)
        if config["State"] != state or config["ScheduleExpression"] != expression:
            raise RuntimeError("Schedule did not match request")
    print(config["State"], config["ScheduleExpression"], config["ScheduleExpressionTimezone"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", choices=["ENABLED", "DISABLED"])
    parser.add_argument("--time", help="Local Singapore time in HH:MM")
    args = parser.parse_args()
    configure(boto3.Session(profile_name="briefcast"), args.state, args.time)
