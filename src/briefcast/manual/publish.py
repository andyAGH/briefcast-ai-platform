"""Publish an approved private edition. Never accept arbitrary keys from callers."""

import hashlib
import json
import time
from email.utils import formatdate
from pathlib import Path

import boto3
from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

TABLE = "briefcast-episodes"


def verify(data, row):
    if len(data) != row["size_bytes"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError("Unexpected audio bytes")


def publish(release, storage, db):
    bucket = release["bucket"]
    rows = release["rows"]
    serialize = TypeSerializer().serialize
    deserialize = TypeDeserializer().deserialize
    existing = 0
    for row in rows:
        key = {k: serialize(row[k]) for k in ("feed_id", "episode_id")}
        old = db.get_item(TableName=TABLE, Key=key, ConsistentRead=True).get("Item")
        if old:
            if any(k not in old or deserialize(old[k]) != v for k, v in row.items()):
                raise ValueError("Existing episode conflicts with release")
            existing += 1
    if existing and existing != len(rows):
        raise ValueError("Partial existing release")
    for i, row in enumerate(rows, 1):
        dest = dict(Bucket=bucket, Key=row["audio_key"])
        if not existing:
            audio = storage.get_object(Bucket=bucket, Key=release["prefix"] + f"episode-{i}.mp3")[
                "Body"
            ].read()
            verify(audio, row)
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
        if obj["ContentType"] != "audio/mpeg":
            raise ValueError("Invalid media type")
        verify(obj["Body"].read(), row)
    if not existing:
        now = int(time.time())
        writes = []
        for i, row in enumerate(rows):
            # Keep episode one first in clients sorting by newest publication.
            item = dict(row, published_epoch=now - i, published_at=formatdate(now - i, usegmt=True))
            writes.append(
                dict(
                    Put=dict(
                        TableName=TABLE,
                        Item={k: serialize(v) for k, v in item.items()},
                        ConditionExpression="attribute_not_exists(episode_id)",
                    )
                )
            )
        db.transact_write_items(TransactItems=writes)
    return dict(published=len(rows) - existing, unchanged=existing)


def handler(event, context):
    raw = Path(__file__).with_name("release.json").read_bytes()
    if event != {"publish": hashlib.sha256(raw).hexdigest()}:
        raise ValueError("Unknown release")
    return publish(json.loads(raw), boto3.client("s3"), boto3.client("dynamodb"))
