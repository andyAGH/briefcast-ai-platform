"""Rank topic groups from cached headline and preference vectors."""

import json
from datetime import datetime
from itertools import combinations
from pathlib import Path
from statistics import mean

import boto3
from boto3.dynamodb.conditions import Key

from briefcast.ranking.embed import DIM, MODEL, decode, digest, select
from briefcast.ranking.similarity import cosine, group


def cluster(rows, vectors, prefs, end):
    n = len(rows)
    sim = [[0.0] * n for _ in rows]
    for i, j in combinations(range(n), 2):
        sim[i][j] = sim[j][i] = cosine(vectors[i], vectors[j])
    affinities = [[cosine(v, p) for p in prefs] for v in vectors]
    candidates = []
    for ids in group(range(n), sim, 0.20):
        matches = [mean(affinities[i][p] for i in ids) for p in range(len(prefs))]
        coherence = mean([sim[i][j] for i, j in combinations(ids, 2)] or [0])
        freshness = mean(
            1 - (end - datetime.fromisoformat(rows[i]["published_at"])).total_seconds() / 86400
            for i in ids
        )
        sources = len({rows[i]["source"] for i in ids})
        # Weights are 55 for preference and 15 each for recency, diversity and cohesion.
        score = (
            55 * min(1, max(0, max(matches)) / 0.30)
            + 15 * freshness
            + 15 * (sources > 1)
            + 15 * min(1, max(0, coherence) / 0.55)
        )
        candidates.append(
            dict(
                ids=ids,
                score=round(score, 3),
                matches=[round(m, 4) for m in matches],
                coherence=round(coherence, 4),
                publishers=sources,
            )
        )
    candidates.sort(key=lambda g: -g["score"])
    # Keep singletons for discovery. They cannot anchor a multi-story episode.
    multi = [g for g in candidates if len(g["ids"]) > 1]
    return dict(
        comparisons=n * (n - 1) // 2,
        groups=candidates,
        shortlist=multi[:4],
        articles=[
            {k: r[k] for k in ("article_id", "title", "url", "source", "published_at")}
            for r in rows
        ],
    )


def query(table):
    kw = dict(KeyConditionExpression=Key("topic").eq("technology"), ConsistentRead=True)
    while True:
        page = table.query(**kw)
        yield from page["Items"]
        if not page.get("LastEvaluatedKey"):
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def handler(event, context):
    if event.get("action") != "cluster":
        raise ValueError("Expected cluster action")
    db = boto3.resource("dynamodb")
    rows = select(query(db.Table("briefcast-articles")), event)
    cache = {v["article_id"]: v for v in query(db.Table("briefcast-embeddings"))}
    vectors = []
    for r in rows:
        v = cache[r["article_id"]]
        if (
            v["signature"] != digest([MODEL, DIM, True, r["title"]])
            or v["model_id"] != MODEL
            or v["dimensions"] != DIM
            or not v["normalized"]
            or v["encoding"] != "float32-le"
        ):
            raise ValueError("Embedding mismatch")
        vectors.append(decode(v["vector"]))
    prefs = json.loads((Path(__file__).resolve().parents[1] / "profile.json").read_text())
    result = cluster(rows, vectors, prefs, datetime.fromisoformat(event["end_utc"]))
    return dict(result, end_utc=event["end_utc"], snapshot=event["snapshot"], profile=digest(prefs))
