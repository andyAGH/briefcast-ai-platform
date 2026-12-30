"""Manual daily workflow. Persist membership before invoking paid stages."""

import argparse
import json
from datetime import datetime
from pathlib import Path

import boto3
from botocore.config import Config

from briefcast.ranking.embed import digest, select
from briefcast.ranking.semantic import query


def manifest(crawl, rows):
    ids = sorted(crawl["article_ids"])
    if len(ids) != crawl["unique"] or len(set(ids)) != len(ids) or len(ids) > 200:
        raise ValueError("Check count or increase budget after review.")
    by_id = {r["article_id"]: r for r in rows}
    event = dict(
        article_ids=ids,
        end_utc=crawl["end_utc"],
        snapshot=digest([(i, by_id[i]["title"]) for i in ids]),
    )
    if ids:
        select(by_id.values(), event)
    return event


def run():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--new", action="store_true")
    mode.add_argument("--resume", type=Path)
    args = parser.parse_args()
    session = boto3.Session(profile_name="briefcast")
    if session.region_name != "ap-south-1":
        raise ValueError("Check AWS profile")
    client = session.client(
        "lambda", config=Config(read_timeout=210, retries={"total_max_attempts": 1})
    )

    def invoke(stage, event):
        result = client.invoke(
            FunctionName="briefcast-technology-" + stage, Payload=json.dumps(event).encode()
        )
        if "FunctionError" in result:
            raise RuntimeError(stage + " failed")
        return json.load(result["Payload"])

    def write(path, value):
        tmp = path.with_suffix(".part")
        tmp.write_text(json.dumps(value, indent=2))
        tmp.replace(path)

    if args.new:
        crawl = invoke("ingest", {"action": "crawl"})
        folder = Path("local/batches") / datetime.fromisoformat(crawl["end_utc"]).strftime(
            "%Y%m%dT%H%M%S%f"
        )
        folder.mkdir(parents=True)
        print(folder, flush=True)
        write(folder / "crawl.json", crawl)
        if crawl["status"] != "ok":
            raise RuntimeError("Incomplete feed coverage. Inspect crawl.json before retrying.")
        event = manifest(crawl, query(session.resource("dynamodb").Table("briefcast-articles")))
        write(folder / "manifest.json", event)
    else:
        folder = args.resume
        event = json.loads((folder / "manifest.json").read_text())
    if not event["article_ids"]:
        print("Quiet day. No model calls.")
        return
    for stage, action in [("embed", "embed"), ("cluster", "cluster"), ("review", "review")]:
        path = folder / (stage + ".json")
        if path.exists():
            result = json.loads(path.read_text())
        else:
            result = invoke(stage, dict(event, action=action))
            result.setdefault("snapshot", event["snapshot"])
            write(path, result)
        if result["snapshot"] != event["snapshot"]:
            raise ValueError("Snapshot mismatch")
        if stage == "review" and result["state"] == "needs_review":
            raise ValueError("Review requires manual inspection.")
        print(stage, result.get("state", "ok"))


if __name__ == "__main__":
    run()
