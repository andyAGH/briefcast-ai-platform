"""Phase 12 coordinator. Inline Lambda, with no permission to invoke other functions."""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Key


def claim(table, request, started, owner):
    mode = request.get("mode", "preview")
    if mode not in ("preview", "daily", "fixture"):
        raise ValueError("Unknown mode")
    if mode == "preview":
        return dict(state="preview")
    # Manual and scheduled runs share the same Singapore calendar day.
    day = datetime.fromisoformat(started).astimezone(timezone(timedelta(hours=8))).date()
    key = f"technology/{day}"
    if mode == "fixture":
        case = request.get("case", "normal")
        if case not in ("normal", "partial", "quiet", "revision", "revision2", "revision12d"):
            raise ValueError("Unknown fixture")
        key = f"fixture/{case}/{day}"
    run = dict(edition=key, owner=owner, state="claimed", mode=mode)
    try:
        table.put_item(Item=run, ConditionExpression="attribute_not_exists(edition)")
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return dict(state="duplicate", edition=key)
    if mode == "fixture":
        ids = [] if case == "quiet" else ["sample"]
        run["crawl"] = dict(
            status="partial" if case == "partial" else "ok",
            article_ids=ids,
            unique=len(ids),
            end_utc=started,
        )
    return run


def freeze(crawl, articles):
    ids = sorted(crawl["article_ids"])
    if len(ids) != crawl["unique"] or len(set(ids)) != len(ids) or len(ids) > 200:
        raise ValueError("Invalid article count")
    if not ids:
        return None
    if articles is None:
        titles = {"sample": "Synthetic headline"}
    else:
        args = dict(
            KeyConditionExpression=Key("topic").eq("technology"),
            ConsistentRead=True,
            ProjectionExpression="article_id,title,published_at",
        )
        stored = {}
        wanted = set(ids)
        while True:
            page = articles.query(**args)
            stored.update((r["article_id"], r) for r in page["Items"] if r["article_id"] in wanted)
            if "LastEvaluatedKey" not in page:
                break
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        if set(stored) != wanted:
            raise ValueError("Missing stored articles before freeze")
        # Publishers can resurface an old URL. Conditional ingestion preserves its first date.
        end = datetime.fromisoformat(crawl["end_utc"])
        titles = {
            i: r["title"]
            for i, r in stored.items()
            if end - timedelta(hours=24) < datetime.fromisoformat(r["published_at"]) <= end
        }
        ids = sorted(titles)
        print(
            json.dumps(
                dict(
                    stage="freeze",
                    candidates=len(wanted),
                    eligible=len(ids),
                    outside_window=len(wanted) - len(ids),
                )
            )
        )
        if not ids:
            return None
        if sum(len(t.encode()) for t in titles.values()) > 32000:
            raise ValueError("Stored headline byte limit exceeded")
    # Same ordered fingerprint as batch.manifest. Embed rechecks source, age and byte limit.
    pairs = [(i, titles[i]) for i in ids]
    snapshot = hashlib.sha256(json.dumps(pairs).encode()).hexdigest()
    return dict(article_ids=ids, end_utc=crawl["end_utc"], snapshot=snapshot)


def advance(run, articles):
    if "failure" in run:
        return "failed"
    if "crawl" in run:
        crawl = run.pop("crawl")
        if crawl["status"] != "ok":
            return "incomplete"
        run["batch"] = freeze(crawl, articles)
        if not run["batch"]:
            return "skipped"
        if run["mode"] == "daily":
            return "ready"
        run["report"] = dict(
            state="proposed",
            snapshot=run["batch"]["snapshot"],
            review={"episodes": [{"title": "Synthetic proposal"}]},
        )
        if run.get("edition", "").startswith("fixture/revision"):
            return "verify"
    report = run["report"]
    if report.get("snapshot") != run["batch"]["snapshot"]:
        return "failed"
    episodes = report.get("scripts", {}).get("episodes", [])
    if any(ep.get("state") == "verified" for ep in episodes):
        return "scripts_ready"
    return "skipped"


def handler(event, context):
    db = boto3.resource("dynamodb")
    table = db.Table(os.environ["RUNS"])
    if "request" in event:
        return claim(table, event["request"], event["started"], event["owner"])
    articles = db.Table("briefcast-articles") if event["mode"] == "daily" else None
    previous = event["state"]
    event["state"] = advance(event, articles)
    # Store the model response as JSON so decimal scores survive DynamoDB serialization.
    item = dict(event)
    if "report" in item:
        item["report"] = json.dumps(item["report"])
    table.put_item(
        Item=item,
        ConditionExpression="#owner = :owner AND #s = :previous",
        ExpressionAttributeNames={"#owner": "owner", "#s": "state"},
        ExpressionAttributeValues={":owner": event["owner"], ":previous": previous},
    )
    if event["state"] == "verify":
        return event
    return {k: v for k, v in event.items() if k != "report"}
