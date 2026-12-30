"""Manual, bounded Technology headline embeddings."""

import hashlib
import json
import math
import struct
from datetime import UTC, datetime, timedelta

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

from briefcast.sources.ingestion import SOURCES

MODEL = "amazon.titan-embed-text-v2:0"
DIM = 1024
FORMAT = "<1024f"


def digest(data):
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def decode(data):
    vector = struct.unpack(FORMAT, bytes(data))
    if not math.isclose(math.hypot(*vector), 1, abs_tol=0.001):
        raise ValueError("Invalid normalized vector")
    return vector


def select(rows, event):
    end = datetime.fromisoformat(event["end_utc"])
    ids = event.get("article_ids")
    if ids is not None:
        if not isinstance(ids, list) or len(ids) != len(set(ids)):
            raise ValueError("Invalid membership")
        rows = [r for r in rows if r["article_id"] in ids]
        if len(rows) != len(ids):
            raise ValueError("Missing batch articles")
    chosen = sorted(
        (
            r
            for r in rows
            if r["source"] in SOURCES
            and r["feed_url"] == SOURCES[r["source"]]
            and end - timedelta(hours=24) < datetime.fromisoformat(r["published_at"]) <= end
        ),
        key=lambda r: r["article_id"],
    )
    fingerprint = digest([(r["article_id"], r["title"]) for r in chosen])
    if ids is not None and len(chosen) != len(ids):
        raise ValueError(f"Source or time window rejected {len(ids) - len(chosen)} frozen articles")
    if not 0 < len(chosen) <= 200:
        raise ValueError("Embedding article count outside 1-200")
    if fingerprint != event["snapshot"]:
        raise ValueError("Stored headlines changed after freeze")
    if sum(len(r["title"].encode()) for r in chosen) > 32000:
        raise ValueError("Embedding headline byte limit exceeded")
    return chosen


def save(rows, table, runtime):
    tokens = calls = 0
    for row in rows:
        title = row["title"]
        signature = digest([MODEL, DIM, True, title])
        key = dict(topic="technology", article_id=row["article_id"])
        prior = table.get_item(Key=key, ConsistentRead=True).get("Item")
        if prior and prior["signature"] == signature:
            decode(prior["vector"])
            continue
        response = runtime.invoke_model(
            modelId=MODEL,
            contentType="application/json",
            body=json.dumps(dict(inputText=title, dimensions=DIM, normalize=True)),
        )
        body = json.loads(response["body"].read())
        packed = struct.pack(FORMAT, *body["embedding"])
        decode(packed)
        item = dict(
            **key,
            model_id=MODEL,
            dimensions=DIM,
            normalized=True,
            encoding="float32-le",
            vector=packed,
            signature=signature,
            input_tokens=body["inputTextTokenCount"],
            source=row["source"],
            created_at=datetime.now(UTC).isoformat(),
        )
        # Reject a concurrent change instead of overwriting a newer embedding.
        guard = dict(ConditionExpression="attribute_not_exists(article_id)")
        if prior:
            guard = dict(
                ConditionExpression="signature = :previous",
                ExpressionAttributeValues={":previous": prior["signature"]},
            )
        table.put_item(Item=item, **guard)
        calls += 1
        tokens += item["input_tokens"]
    return dict(eligible=len(rows), created=calls, reused=len(rows) - calls, input_tokens=tokens)


def handler(event, context):
    if event.get("action") != "embed":
        raise ValueError("Expected embed action")
    db = boto3.resource("dynamodb")
    table = db.Table("briefcast-articles")
    query = dict(KeyConditionExpression=Key("topic").eq("technology"), ConsistentRead=True)
    rows = []
    while True:
        page = table.query(**query)
        rows.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    chosen = select(rows, event)
    runtime = boto3.client("bedrock-runtime", config=Config(retries={"total_max_attempts": 1}))
    return save(chosen, db.Table("briefcast-embeddings"), runtime)
