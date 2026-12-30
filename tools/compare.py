"""Live headline comparison. Replaying the snapshot is entirely offline."""

import argparse
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import combinations
from pathlib import Path

from briefcast.preview.draft import cluster
from briefcast.ranking.similarity import cosine, group
from briefcast.sources.daily import FEEDS, Article, fetch

ROOT = Path(__file__).resolve().parents[1] / "local"
SNAP = ROOT / "comparison.json"
MODEL = "amazon.titan-embed-text-v2:0"


def collect():
    if not FEEDS:
        raise RuntimeError("Configure daily feeds in local/sources.json")
    import boto3
    from botocore.config import Config

    end = datetime.now(UTC)
    rows = {}
    with ThreadPoolExecutor(6) as pool:
        for source, (items, info) in zip(FEEDS, pool.map(fetch, FEEDS)):
            if "error" in info:
                raise RuntimeError((source, info))
            recent = [a for a in items if end - timedelta(days=1) < a.published <= end]
            print(source, len(recent), info, flush=True)
            for a in recent:
                rows[a.link] = a
    if not rows or len(rows) > 100 or any(len(a.title) > 500 for a in rows.values()):
        raise ValueError("Empty or outside pilot budget")
    ROOT.mkdir(exist_ok=True)
    session = boto3.Session(profile_name="briefcast")
    if session.region_name != "ap-south-1":
        raise ValueError("Unexpected region")
    runtime = session.client("bedrock-runtime", config=Config(retries={"total_max_attempts": 1}))
    records = []
    import hashlib

    calls = tokens = 0
    for a in rows.values():
        key = hashlib.sha256((MODEL + a.title).encode()).hexdigest()
        path = ROOT / (key + ".vector")
        if not path.exists():
            response = runtime.invoke_model(
                modelId=MODEL,
                contentType="application/json",
                body=json.dumps(dict(inputText=a.title, dimensions=1024, normalize=True)),
            )
            data = json.loads(response["body"].read())
            calls += 1
            tokens += data["inputTextTokenCount"]
            path.write_text(json.dumps(data), encoding="utf8")
        data = json.loads(path.read_text(encoding="utf8"))
        vector = data["embedding"]
        if len(vector) != 1024 or not math.isclose(math.hypot(*vector), 1, abs_tol=0.001):
            raise ValueError("Invalid embedding")
        records.append(dict(**vars(a), vector=vector))
    SNAP.write_text(
        json.dumps(dict(end=end, records=records, calls=calls, tokens=tokens), default=str),
        encoding="utf8",
    )


def compare():
    data = json.loads(SNAP.read_text(encoding="utf8"))
    end = datetime.fromisoformat(data["end"])
    rows, vectors = [], []
    for item in data["records"]:
        vectors.append(item.pop("vector"))
        item["published"] = datetime.fromisoformat(item["published"])
        rows.append(Article(**item))
    scores = [[cosine(a, b) for a in vectors] for b in vectors]
    keyword = cluster(rows, end)
    baseline = {
        name: [[rows.index(r) for r in e] for e in events.values()]
        for name, events in keyword.items()
    }
    eligible = [
        i for i, a in enumerate(rows) if not re.search(r"price cut|save up to", a.title, re.I)
    ]
    # A loose threshold suggests discussion themes. Never merge facts automatically.
    themes = group(eligible, scores, 0.20)
    episodes = [g for g in themes if len(g) >= 3][:4]
    pairs = [
        [i, j, round(scores[i][j], 4)] for i, j in combinations(eligible, 2) if scores[i][j] >= 0.55
    ]
    report = dict(
        end=str(end),
        calls=data["calls"],
        tokens=data["tokens"],
        baseline=baseline,
        themes=themes,
        episodes=episodes,
        pairs=pairs,
        articles=[vars(a) for a in rows],
    )
    (ROOT / "cluster-report.json").write_text(
        json.dumps(report, default=str, indent=2), encoding="utf8"
    )
    print(
        "Window end", end, "articles", len(rows), "calls", data["calls"], "tokens", data["tokens"]
    )
    print("Keyword", baseline)
    print("Review possible matches", pairs)
    for index, g in enumerate(episodes, 1):
        print("Episode", index, g)
        for i in g:
            print(rows[i].source, ascii(rows[i].title))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    if parser.parse_args().live:
        collect()
    compare()
