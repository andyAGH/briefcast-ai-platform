"""Provision scoped Lambda logs for BriefCast in Mumbai."""

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import boto3

PREFIX = "briefcast-technology-"
DAYS = 14


def configure(session):
    if session.region_name != "ap-south-1":
        raise ValueError("Unexpected AWS region")
    logs = session.client("logs")
    iam = session.client("iam")
    functions = session.client("lambda").get_paginator("list_functions")
    groups = defaultdict(list)
    for page in functions.paginate():
        for fn in page["Functions"]:
            name = fn["FunctionName"]
            if not name.startswith(PREFIX):
                continue
            group = "/aws/lambda/" + name
            if fn["LoggingConfig"]["LogGroup"] != group:
                raise ValueError("Unexpected log destination")
            account = fn["FunctionArn"].split(":")[4]
            groups[fn["Role"].split("/")[-1]].append(group)

    def provision(role):
        resources = []
        for group in groups[role]:
            try:
                logs.create_log_group(logGroupName=group)
            except logs.exceptions.ResourceAlreadyExistsException:
                pass
            logs.put_retention_policy(logGroupName=group, retentionInDays=DAYS)
            resources.append(f"arn:aws:logs:ap-south-1:{account}:log-group:{group}:log-stream:*")
        policy = dict(
            Version="2012-10-17",
            Statement=[
                dict(
                    Effect="Allow",
                    Action=["logs:CreateLogStream", "logs:PutLogEvents"],
                    Resource=resources,
                )
            ],
        )
        iam.put_role_policy(
            RoleName=role, PolicyName="BriefCastLogStreams", PolicyDocument=json.dumps(policy)
        )
        saved = iam.get_role_policy(RoleName=role, PolicyName="BriefCastLogStreams")[
            "PolicyDocument"
        ]
        if saved != policy:
            raise RuntimeError("Unexpected log stream permissions")

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(provision, groups))
    configured = {
        g["logGroupName"]: g.get("retentionInDays")
        for page in logs.get_paginator("describe_log_groups").paginate(
            logGroupNamePrefix="/aws/lambda/" + PREFIX
        )
        for g in page["logGroups"]
    }
    expected = {group for names in groups.values() for group in names}
    if not expected or any(configured.get(group) != DAYS for group in expected):
        raise RuntimeError("Check retention")
    print(len(expected), "Lambda log groups verified with", DAYS, "days retention")


if __name__ == "__main__":
    configure(boto3.Session(profile_name="briefcast"))
