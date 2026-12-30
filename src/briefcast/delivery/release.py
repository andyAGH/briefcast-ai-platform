"""Private release of verified editions only. No caller-supplied text or object keys."""

import hashlib
import json
import os
import re
import time
from email.utils import formatdate

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from briefcast.delivery.audio_tools import chunks, frames


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked_script(ep, batch):
    if ep["state"] != "verified" or ep["gate"] != "12E" or ep["reason"] != "passed":
        raise ValueError("No verified script")
    paragraphs = ep["paragraphs"]
    if not 6 <= len(paragraphs) <= 10 or len(ep["audit"]) != len(paragraphs):
        raise ValueError("Incomplete audit")
    if not 2 <= len(set(ep["ids"])) <= 4:
        raise ValueError("Evidence count")
    for i, (para, check) in enumerate(zip(paragraphs, ep["audit"], strict=True), 1):
        if check["number"] != i or check["supported"] is not True or not para["ids"]:
            raise ValueError("Failed audit")
    ids = {i for para in paragraphs for i in para["ids"]}
    if ids != set(ep["ids"]) or ids != {e["id"] for e in ep["evidence"]}:
        raise ValueError("Evidence coverage")
    for e in ep["evidence"]:
        i = e["id"]
        if type(i) is not int or i < 0 or e["article_id"] != batch["article_ids"][i]:
            raise ValueError("Source mismatch")
    text = "\n\n".join(p["text"] for p in paragraphs)
    if digest(text.encode()) != ep["sha256"] or not 450 <= len(text.split()) <= 550:
        raise ValueError("Changed script")
    return text


def render(text, polly):
    speech = text.replace("SMTP AUTH", "S M T P auth").replace("OAuth", "O Auth")
    parts = []
    for block in chunks(speech):
        response = polly.synthesize_speech(
            VoiceId="Jasmine",
            Engine="neural",
            LanguageCode="en-SG",
            TextType="ssml",
            Text=block,
            OutputFormat="mp3",
            SampleRate="24000",
        )
        with response["AudioStream"] as stream:
            parts.append(frames(stream.read())[0])
    data, duration = frames(b"".join(parts))
    if not 180000 <= duration <= 300000 or len(data) > 4200000:
        raise ValueError("Outside feed playback limits")
    return data, duration


def publish(ep, batch, day, table, storage, polly, bucket, previous):
    text = checked_script(ep, batch)
    article_ids = sorted(e["article_id"] for e in ep["evidence"])
    eid = day + "-auto-" + digest(json.dumps(article_ids).encode())[:16]
    for row in previous:
        if row["episode_id"] == eid:
            if row.get("script_hash") != ep["sha256"]:
                raise ValueError("Revision conflict")
            return dict(id=eid, state="unchanged")
        if set(article_ids).intersection(row.get("article_ids", [])):
            return dict(id=eid, state="already_covered")

    audio, duration = render(text, polly)
    key = "technology/auto/" + eid + "/" + ep["sha256"] + ".mp3"
    dest = dict(Bucket=bucket, Key=key)
    try:
        storage.put_object(
            **dest,
            Body=audio,
            IfNoneMatch="*",
            ContentType="audio/mpeg",
            ServerSideEncryption="AES256",
        )
    except ClientError as exc:
        if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 412:
            raise
    obj = storage.get_object(**dest)
    stored = obj["Body"].read()
    if obj["ContentType"] != "audio/mpeg" or digest(audio) != digest(stored):
        raise ValueError("Audio readback mismatch")
    sources = ", ".join(dict.fromkeys(e["origin"] for e in ep["evidence"]))
    summary = "Reporting based on " + sources + "."
    for e in ep["evidence"]:
        if e.get("licence"):
            summary += " Adapted from " + e["origin"] + " " + e["url"] + " " + e["licence"]
    epoch = int(time.time())
    row = dict(
        feed_id="technology",
        episode_id=eid,
        status="private_ready",
        published_at=formatdate(epoch, usegmt=True),
        published_epoch=epoch,
        title=ep["title"],
        summary=summary,
        article_ids=article_ids,
        audio_key=key,
        duration_ms=duration,
        sha256=digest(audio),
        script_hash=ep["sha256"],
        size_bytes=len(audio),
        style="journalistic",
        voice="Jasmine",
    )
    # The feed sees the item only after the private MP3 has been read back.
    table.put_item(Item=row, ConditionExpression="attribute_not_exists(episode_id)")
    previous.append(row)
    return dict(id=eid, state="published", duration_ms=duration, size_bytes=len(audio))


def handler(event, context):
    edition = event["edition"]
    if not re.fullmatch(r"technology/\d{4}-\d{2}-\d{2}(-replay)?", edition):
        raise ValueError("Unexpected edition")
    db = boto3.resource("dynamodb")
    run = db.Table("briefcast-editions").get_item(Key={"edition": edition}, ConsistentRead=True)[
        "Item"
    ]
    report = json.loads(run["report"])
    if run["state"] != "scripts_ready" or report["snapshot"] != run["batch"]["snapshot"]:
        raise ValueError("Edition unavailable")
    table = db.Table("briefcast-episodes")
    args = dict(KeyConditionExpression=Key("feed_id").eq("technology"), ConsistentRead=True)
    previous = []
    while True:
        page = table.query(**args)
        previous.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    storage = boto3.client("s3")
    polly = boto3.client("polly", config=Config(retries={"total_max_attempts": 1}))
    results = []
    for ep in report["scripts"]["episodes"]:
        if ep["state"] != "verified":
            continue
        try:
            results.append(
                publish(
                    ep,
                    run["batch"],
                    edition.split("/")[1][:10],
                    table,
                    storage,
                    polly,
                    os.environ["BUCKET"],
                    previous,
                )
            )
        except (ValueError, KeyError, IndexError, TypeError, ClientError, BotoCoreError) as exc:
            results.append(dict(slot=ep["slot"], state="failed", error=type(exc).__name__))
    return dict(results=results, failed=any(r["state"] == "failed" for r in results))
