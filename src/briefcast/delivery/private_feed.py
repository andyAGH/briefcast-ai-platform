"""Private Technology feed. Never log events or subscriber URLs."""

import base64
import hashlib
import hmac
import os
import re
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import boto3
from boto3.dynamodb.conditions import Key

COVER = "cover-2d9aa8ea4ad9.jpg"


def reply(status, data=b"", mime="text/plain", head=False, **headers):
    return dict(
        statusCode=status,
        isBase64Encoded=True,
        headers={
            "content-type": mime,
            "cache-control": "private, no-store",
            "referrer-policy": "no-referrer",
            "x-content-type-options": "nosniff",
            "x-robots-tag": "noindex, nofollow",
            **headers,
        },
        body=base64.b64encode(data).decode(),
    )


WINDOW = timedelta(days=7)


def published(row, now):
    if row.get("status") != "private_ready":
        return None
    try:
        stamp = parsedate_to_datetime(row["published_at"])
        if stamp.tzinfo is not None and stamp <= now:
            return stamp
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        pass
    return None


def recent(table, now):
    # Episode IDs can reflect the editorial date rather than the publication date.
    # DynamoDB BETWEEN is inclusive. Publication times have one-second precision.
    end = int(now.timestamp())
    start = end - int(WINDOW.total_seconds()) + 1
    args = dict(
        IndexName="by-publication",
        ScanIndexForward=False,
        KeyConditionExpression=Key("feed_id").eq("technology")
        & Key("published_epoch").between(start, end),
    )
    selected = []
    while True:
        page = table.query(**args)
        for row in page["Items"]:
            stamp = published(row, now)
            if stamp and now - WINDOW < stamp:
                selected.append((stamp, row))
        if not page.get("LastEvaluatedKey"):
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    selected.sort(key=lambda item: (item[0], item[1]["episode_id"]), reverse=True)
    return [row for _, row in selected]


def archived_media(table, filename, now):
    # A saved private enclosure may outlive the RSS listing.
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}\.mp3", filename):
        return None
    key = Key("feed_id").eq("technology") & Key("episode_id").eq(filename[:-4])
    rows = table.query(KeyConditionExpression=key, ConsistentRead=True)["Items"]
    return next((row for row in rows if published(row, now)), None)


def rss(rows, root):
    xml = ET.Element(
        "rss", version="2.0", **{"xmlns:itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
    )
    channel = ET.SubElement(xml, "channel")

    def tag(node, name, text):
        ET.SubElement(node, name).text = text

    for name, text in [
        ("title", "BriefCast Technology"),
        ("link", root + "/show.html"),
        ("language", "en-SG"),
        ("description", "Private technology reporting and analysis from BriefCast."),
        ("itunes:author", "BriefCast AI"),
        ("itunes:block", "Yes"),
        ("itunes:explicit", "false"),
        ("itunes:type", "episodic"),
    ]:
        tag(channel, name, text)
    ET.SubElement(channel, "itunes:category", text="Technology")
    cover = root + "/" + COVER
    ET.SubElement(channel, "itunes:image", href=cover)
    image = ET.SubElement(channel, "image")
    tag(image, "url", cover)
    tag(image, "title", "BriefCast Technology")
    tag(image, "link", root + "/show.html")
    for row in rows:
        item = ET.SubElement(channel, "item")
        eid = row["episode_id"]
        tag(item, "title", row["title"])
        tag(item, "description", row["summary"])
        tag(item, "pubDate", row["published_at"])
        tag(item, "itunes:duration", str(round(int(row["duration_ms"]) / 1000)))
        ET.SubElement(item, "guid", isPermaLink="false").text = "briefcast:technology:" + eid
        ET.SubElement(
            item,
            "enclosure",
            url=root + "/" + eid + ".mp3",
            length=str(row["size_bytes"]),
            type="audio/mpeg",
        )
    return ET.tostring(xml, encoding="utf-8", xml_declaration=True)


def bounds(value, size):
    m = re.fullmatch(r"bytes=(\d{0,16})-(\d{0,16})", value)
    if not m or not any(m.groups()):
        raise ValueError
    left, right = m.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(size - 1, int(right)) if left and right else size - 1
    if start > end:
        raise ValueError
    return start, end


def handler(event, context):
    try:
        return serve(event)
    except Exception:
        return reply(503)


def serve(event):
    method = event["requestContext"]["http"]["method"]
    path = event["rawPath"].split("/")
    if method not in ("HEAD", "GET") or len(path) != 4 or path[1] != "technology":
        return reply(404)
    token, file = path[2:]
    if not token or not file:
        return reply(404)
    feed = file == "feed.xml"
    digest = hashlib.sha256(token.encode()).hexdigest()
    if not hmac.compare_digest(digest, os.environ["FEED_HASH" if feed else "MEDIA_HASH"]):
        return reply(404)
    if file == COVER:
        obj = boto3.client("s3").get_object(
            Bucket=os.environ["BUCKET"], Key="technology/artwork/" + COVER
        )
        return reply(
            200,
            obj["Body"].read(),
            "image/jpeg",
            **{"cache-control": "private, max-age=86400", "etag": obj["ETag"]},
        )
    if file == "show.html":
        return reply(
            200,
            b"<!doctype html><title>BriefCast Technology</title><h1>BriefCast Technology</h1><p>Private technology reporting and analysis.</p>",
            "text/html; charset=utf-8",
        )
    table = boto3.resource("dynamodb").Table(os.environ["TABLE"])
    now = datetime.now(UTC)
    # Gateway derives Content-Length from the payload and suppresses HEAD bodies itself.
    head = method == "HEAD"
    if feed:
        media = hashlib.sha256(("audio:" + token).encode()).hexdigest()
        data = rss(recent(table, now), os.environ["BASE"] + "/technology/" + media)
        return reply(
            200,
            data,
            "application/rss+xml; charset=utf-8",
            head,
            **{"content-length": str(len(data))},
        )
    row = archived_media(table, file, now)
    if not row:
        return reply(404)
    size = int(row["size_bytes"])
    value = event.get("headers", {}).get("range")
    headers = {"accept-ranges": "bytes"}
    args = dict(Bucket=os.environ["BUCKET"], Key=row["audio_key"])
    if value:
        try:
            start, end = bounds(value, size)
        except ValueError:
            return reply(416, **{"content-range": f"bytes */{size}"})
        args["Range"] = f"bytes={start}-{end}"
        headers["content-range"] = f"bytes {start}-{end}/{size}"
        size = end - start + 1
    headers["content-length"] = str(size)
    audio = boto3.client("s3").get_object(**args)["Body"].read()
    return reply(206 if value else 200, audio, "audio/mpeg", head, **headers)
