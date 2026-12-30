"""Deploy the Technology workflow without changing an existing schedule."""

import json
import time

import boto3

from ops.build import package


def definition(arns):
    def task(name, nxt, params=None, result="$", catch=False):
        state = dict(
            Type="Task", Resource=arns[name], Next=nxt, ResultPath=result, TimeoutSeconds=300
        )
        if params:
            state["Parameters"] = params
        if catch:
            state["Catch"] = [
                dict(ErrorEquals=["States.ALL"], ResultPath="$.failure", Next="RecordFailure")
            ]
        if name in ("ingest", "embed", "review"):
            state["Retry"] = [
                dict(
                    ErrorEquals=["Lambda.TooManyRequestsException"],
                    IntervalSeconds=3,
                    MaxAttempts=2,
                    BackoffRate=2,
                )
            ]
        return state

    def route(default, **paths):
        return dict(
            Type="Choice",
            Default=default,
            Choices=[dict(Variable="$.state", StringEquals=k, Next=v) for k, v in paths.items()],
        )

    def model(name, nxt, path):
        params = {
            "action": name,
            **{k + ".$": "$.batch." + k for k in ("article_ids", "snapshot", "end_utc")},
        }
        return task(name, nxt, params, path, True)

    # The review Lambda calls clustering internally. No state can publish a proposal.
    states = dict(
        Claim=task(
            "coordinate",
            "Route",
            {"request.$": "$", "owner.$": "$$.Execution.Id", "started.$": "$$.Execution.StartTime"},
        ),
        Route=route("SelectSource", preview="Preview", duplicate="Duplicate"),
        Preview=task("ingest", "PreviewComplete", {"action": "preview"}),
        SelectSource=dict(
            Type="Choice",
            Choices=[dict(Variable="$.mode", StringEquals="fixture", Next="Freeze")],
            Default="Crawl",
        ),
        Crawl=task("ingest", "Freeze", {"action": "crawl"}, "$.crawl", True),
        Freeze=task("coordinate", "Outcome", catch=True),
        Embed=model("embed", "ClusterAndReview", "$.embedding"),
        ClusterAndReview=model("review", "VerifyAndRevise", "$.report"),
        ResearchAndScript=task(
            "autonomy",
            "Save",
            {"mode.$": "$.mode", "batch.$": "$.batch", "report.$": "$.report"},
            "$.report",
            True,
        ),
        VerifyAndRevise=task(
            "revision",
            "ResearchAndScript",
            {"mode.$": "$.mode", "batch.$": "$.batch", "report.$": "$.report"},
            "$.report",
            True,
        ),
        Save=task("coordinate", "Outcome", catch=True),
        RecordFailure=task(
            "coordinate",
            "Stopped",
            {
                "edition.$": "$.edition",
                "owner.$": "$.owner",
                "mode.$": "$.mode",
                "state.$": "$.state",
                "failure.$": "$.failure.Error",
            },
        ),
        Outcome=route(
            "Stopped",
            ready="Embed",
            verify="VerifyAndRevise",
            skipped="QuietDay",
            scripts_ready="NarrateAndPublish",
        ),
        NarrateAndPublish=task("release", "ReleaseOutcome", {"edition.$": "$.edition"}),
        ReleaseOutcome=dict(
            Type="Choice",
            Choices=[dict(Variable="$.failed", BooleanEquals=True, Next="Stopped")],
            Default="ReleaseComplete",
        ),
        Stopped=dict(Type="Fail", Error="EditionStopped"),
    )
    for key in ("PreviewComplete", "QuietDay", "Duplicate", "ReleaseComplete"):
        states[key] = dict(Type="Succeed")
    states["VerifyAndRevise"]["TimeoutSeconds"] = 750
    states["ResearchAndScript"]["TimeoutSeconds"] = 750
    return dict(StartAt="Claim", TimeoutSeconds=2700, States=states)


def deploy_function(lam, name, role, module, timeout, memory, variables=None):
    handler = "workflow.handler" if module == "workflow" else f"briefcast.{module}.handler"
    code = package(module)
    try:
        info = lam.get_function_configuration(FunctionName=name)
    except lam.exceptions.ResourceNotFoundException:
        lam.create_function(
            FunctionName=name,
            Runtime="python3.13",
            Role=role,
            Handler=handler,
            Timeout=timeout,
            MemorySize=memory,
            Environment={"Variables": variables or {}},
            Code={"ZipFile": code},
        )
        lam.get_waiter("function_active_v2").wait(FunctionName=name)
    else:
        if info["Role"] != role or info["Handler"] != handler:
            raise RuntimeError("Unexpected function role or handler")
        current = info.get("Environment", {}).get("Variables", {})
        if variables and any(current.get(k) != v for k, v in variables.items()):
            raise RuntimeError("Unexpected function environment")
        lam.update_function_code(FunctionName=name, ZipFile=code, RevisionId=info["RevisionId"])
        lam.get_waiter("function_updated_v2").wait(FunctionName=name)


def deploy():
    s = boto3.Session(profile_name="briefcast")
    who = s.client("sts").get_caller_identity()
    region = s.region_name
    if region != "ap-south-1" or ":assumed-role/" not in who["Arn"]:
        raise RuntimeError("Check AWS profile")
    account = who["Account"]
    prefix = "briefcast-technology-"
    name = prefix + "daily"
    iam, lam, sf, scheduler = [s.client(k) for k in ("iam", "lambda", "stepfunctions", "scheduler")]
    arns = {
        k: lam.get_function_configuration(FunctionName=prefix + k)["FunctionArn"]
        for k in ("ingest", "embed", "review")
    }
    arns["coordinate"] = f"arn:aws:lambda:{region}:{account}:function:{prefix}coordinate"
    arns["revision"] = arns["coordinate"].removesuffix("coordinate") + "revision"
    arns["autonomy"] = arns["coordinate"].removesuffix("coordinate") + "autonomy"
    arns["release"] = arns["coordinate"].removesuffix("coordinate") + "release"
    machine = f"arn:aws:states:{region}:{account}:stateMachine:{name}"
    spec = json.dumps(definition(arns))
    check = sf.validate_state_machine_definition(definition=spec)
    if check["result"] != "OK":
        raise RuntimeError(check["diagnostics"])
    print("Definition validated", flush=True)
    db = s.resource("dynamodb")
    articles = db.Table("briefcast-articles").table_arn
    table = db.Table("briefcast-editions")
    try:
        table.load()
    except db.meta.client.exceptions.ResourceNotFoundException:
        table = db.create_table(
            TableName=table.name,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[dict(AttributeName="edition", AttributeType="S")],
            KeySchema=[dict(AttributeName="edition", KeyType="HASH")],
        )
        table.wait_until_exists(WaiterConfig={"Delay": 2, "MaxAttempts": 40})
    if table.key_schema != [dict(AttributeName="edition", KeyType="HASH")]:
        raise RuntimeError("Unexpected edition table")
    print("Edition table ready", flush=True)

    def role(service, permissions, suffix=None):
        key = name + "-" + (suffix or service)
        trust = dict(
            Effect="Allow",
            Principal={"Service": service + ".amazonaws.com"},
            Action="sts:AssumeRole",
        )
        if service == "scheduler":
            trust["Condition"] = {
                "StringEquals": {
                    "aws:SourceAccount": account,
                    "aws:SourceArn": f"arn:aws:scheduler:{region}:{account}:schedule-group/default",
                }
            }
        if service == "states":
            trust["Condition"] = {"ArnEquals": {"aws:SourceArn": machine}}

        def policy(items):
            return json.dumps(dict(Version="2012-10-17", Statement=items))

        try:
            r = iam.create_role(
                RoleName=key,
                AssumeRolePolicyDocument=policy([trust]),
                Description="BriefCast Phase 12 pilot",
            )["Role"]
        except iam.exceptions.EntityAlreadyExistsException:
            r = iam.get_role(RoleName=key)["Role"]
            if r.get("Description") != "BriefCast Phase 12 pilot":
                raise RuntimeError("Unknown role")
        iam.put_role_policy(RoleName=key, PolicyName="pilot", PolicyDocument=policy(permissions))
        return r["Arn"]

    coord = role(
        "lambda",
        [
            dict(Effect="Allow", Action="dynamodb:PutItem", Resource=table.table_arn),
            dict(
                Effect="Allow",
                Action="dynamodb:Query",
                Resource=articles,
                Condition={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["technology"]}},
            ),
        ],
    )
    editor = role(
        "lambda",
        [
            dict(
                Effect="Allow",
                Action="dynamodb:Query",
                Resource=articles,
                Condition={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["technology"]}},
            ),
            dict(
                Effect="Allow",
                Action="bedrock:InvokeModel",
                Resource=[
                    f"arn:aws:bedrock:{region}::foundation-model/{model}"
                    for model in ("openai.gpt-oss-120b-1:0", "qwen.qwen3-235b-a22b-2507-v1:0")
                ],
            ),
        ],
        "revision",
    )
    bucket = lam.get_function_configuration(FunctionName=prefix + "rss")["Environment"][
        "Variables"
    ]["BUCKET"]
    episodes = db.Table("briefcast-episodes").table_arn
    publisher = role(
        "lambda",
        [
            dict(
                Effect="Allow",
                Action="dynamodb:GetItem",
                Resource=table.table_arn,
                Condition={"ForAllValues:StringLike": {"dynamodb:LeadingKeys": ["technology/*"]}},
            ),
            dict(
                Effect="Allow",
                Action=["dynamodb:Query", "dynamodb:PutItem"],
                Resource=episodes,
                Condition={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["technology"]}},
            ),
            dict(
                Effect="Allow",
                Action=["s3:GetObject", "s3:PutObject"],
                Resource=f"arn:aws:s3:::{bucket}/technology/auto/*",
            ),
            dict(
                Effect="Allow",
                Action="polly:SynthesizeSpeech",
                Resource="*",
                Condition={"StringEquals": {"aws:RequestedRegion": region}},
            ),
        ],
        "release",
    )
    runner = role(
        "states",
        [dict(Effect="Allow", Action="lambda:InvokeFunction", Resource=list(arns.values()))],
    )
    timer = role(
        "scheduler", [dict(Effect="Allow", Action="states:StartExecution", Resource=machine)]
    )
    time.sleep(10)
    deploy_function(lam, prefix + "release", publisher, "release", 250, 512, {"BUCKET": bucket})
    for module in ("revision", "autonomy"):
        deploy_function(lam, prefix + module, editor, module, 720, 256)
    deploy_function(lam, prefix + "coordinate", coord, "workflow", 60, 128, {"RUNS": table.name})
    try:
        current = sf.describe_state_machine(stateMachineArn=machine)
    except sf.exceptions.StateMachineDoesNotExist:
        sf.create_state_machine(name=name, roleArn=runner, definition=spec, type="STANDARD")
    else:
        if current["roleArn"] != runner:
            raise RuntimeError("Unknown workflow")
        sf.update_state_machine(stateMachineArn=machine, definition=spec)
    print("Workflow ready", flush=True)
    try:
        schedule = scheduler.get_schedule(Name=name)
    except scheduler.exceptions.ResourceNotFoundException:
        scheduler.create_schedule(
            Name=name,
            State="DISABLED",
            ScheduleExpression="cron(0 6 * * ? *)",
            ScheduleExpressionTimezone="Asia/Singapore",
            FlexibleTimeWindow={"Mode": "OFF"},
            Target=dict(
                Arn=machine,
                RoleArn=timer,
                Input='{"mode":"daily"}',
                RetryPolicy=dict(MaximumRetryAttempts=0, MaximumEventAgeInSeconds=60),
            ),
        )
        schedule = scheduler.get_schedule(Name=name)
    if schedule["Target"]["Arn"] != machine:
        raise RuntimeError("Inspect existing schedule")
    print("Schedule", schedule["State"])


if __name__ == "__main__":
    deploy()
