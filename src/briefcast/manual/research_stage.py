"""Check reviewed claims against stored provenance and live publisher feeds."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3

from briefcast.ranking.embed import digest
from briefcast.ranking.semantic import query
from briefcast.sources import daily
from briefcast.sources.ingestion import SOURCES


def verify(rows, packet, fetch):
    articles = {r["article_id"]: r for r in rows}
    ordered = [articles[k] for k in packet["article_ids"]]
    if digest([(r["article_id"], r["title"]) for r in ordered]) != packet["snapshot"]:
        raise ValueError("Changed evidence")
    ids = [i for ep in packet["episodes"] for i in ep["ids"]]
    if len(set(ids)) != len(ids) or set(ids).intersection(packet["blocked"]):
        raise ValueError("Duplicated prior coverage")
    sources = sorted({ordered[i]["source"] for i in ids})
    with ThreadPoolExecutor(max_workers=5) as pool:
        feeds = dict(zip(sources, pool.map(fetch, sources)))
    for ep in packet["episodes"]:
        ep["checks"] = []
        for i in ep["ids"]:
            row = ordered[i]
            if row["feed_url"] != SOURCES[row["source"]] or not any(
                f["url"] == row["url"] for f in ep["facts"]
            ):
                raise ValueError("Missing source")
            items, info = feeds[row["source"]]
            hits = [a for a in items if a.link == row["url"]]
            state = (
                "archive_only"
                if not hits
                else (
                    "matched"
                    if any(
                        a.title == row["title"] and a.published.isoformat() == row["published_at"]
                        for a in hits
                    )
                    else "changed"
                )
            )
            ep["checks"].append(dict(id=i, source=row["source"], state=state))
        ep["origins"] = sorted(set(f["origin"] for f in ep["facts"]))
    return packet["episodes"]


def handler(event, context):
    packet = json.loads((Path(__file__).resolve().parents[1] / "evidence.json").read_text())
    if event != {"snapshot": packet["snapshot"]}:
        raise ValueError("Unknown research request")
    table = boto3.resource("dynamodb").Table("briefcast-articles")
    return verify(query(table), packet, lambda source: daily.fetch(source, SOURCES))
