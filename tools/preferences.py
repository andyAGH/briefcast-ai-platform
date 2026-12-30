"""Rank cached headlines against natural-language interests, without text rules."""

import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
from statistics import mean

from briefcast.ranking.similarity import cosine, group
from tools.compare import MODEL, ROOT, SNAP

PROFILE = Path(__file__).resolve().parents[1] / "technology-interests.txt"


def interests(live=False):
    texts = [s.strip() for s in PROFILE.read_text(encoding="utf8").splitlines() if s.strip()]
    if not 1 <= len(texts) <= 8 or any(len(s) > 300 for s in texts):
        raise ValueError("Pilot supports 1-8 short descriptions")
    runtime = None
    vectors = []
    for text in texts:
        key = hashlib.sha256((MODEL + text).encode()).hexdigest()
        path = ROOT / (key + ".vector")
        if not path.exists():
            if not live:
                raise SystemExit(
                    "Missing interest vector. Review the profile before using --embed-profile."
                )
            if runtime is None:
                import boto3
                from botocore.config import Config

                session = boto3.Session(profile_name="briefcast")
                if session.region_name != "ap-south-1":
                    raise ValueError("Unexpected region")
                runtime = session.client(
                    "bedrock-runtime", config=Config(retries={"total_max_attempts": 1})
                )
            response = runtime.invoke_model(
                modelId=MODEL,
                contentType="application/json",
                body=json.dumps(dict(inputText=text, dimensions=1024, normalize=True)),
            )
            data = json.loads(response["body"].read())
            path.write_text(json.dumps(data), encoding="utf8")
            print("Profile tokens", data["inputTextTokenCount"])
        v = json.loads(path.read_text(encoding="utf8"))["embedding"]
        if len(v) != 1024 or not math.isclose(math.hypot(*v), 1, abs_tol=0.001):
            raise ValueError("Unexpected embedding")
        vectors.append(v)
    return vectors


def rank(records, end, prefs):
    ids = [
        i
        for i, r in enumerate(records)
        if end - timedelta(days=1) < datetime.fromisoformat(r["published"]) <= end
    ]
    vectors = [records[i]["vector"] for i in ids]
    sim = [[cosine(a, b) for a in vectors] for b in vectors]
    candidates = []
    # Themes come from headline relationships alone. Preferences never gate eligibility.
    for g in group(range(len(ids)), sim, 0.20):
        links = [ids[i] for i in g]
        publishers = {records[i]["source"] for i in links}
        matches = [mean(cosine(vectors[i], p) for i in g) for p in prefs]
        freshness = mean(
            1 - (end - datetime.fromisoformat(records[i]["published"])).total_seconds() / 86400
            for i in links
        )
        coherence = mean([sim[i][j] for i, j in combinations(g, 2)] or [0])
        coverage = float(len(publishers) > 1)
        relevance = max(0, max(matches))
        # Cosines here are small. Saturation points are pilot settings, not probabilities.
        score = (
            55 * min(1, relevance / 0.30)
            + 15 * freshness
            + 15 * coverage
            + 15 * min(1, max(0, coherence) / 0.55)
        )
        candidates.append(
            dict(
                ids=links,
                score=round(score, 3),
                interest=matches.index(max(matches)) + 1,
                affinity=round(relevance, 4),
                sources=len(publishers),
            )
        )
    candidates.sort(key=lambda c: -c["score"])
    # Leave one slot for a less familiar subject. Distance is relative to selected stories.
    chosen = candidates[:3]
    remaining = candidates[3:]
    if remaining:
        index = {i: j for j, i in enumerate(ids)}
        for c in remaining:
            overlap = max(
                sim[index[i]][index[j]] for i in c["ids"] for a in chosen for j in a["ids"]
            )
            c["discovery"] = round(0.5 * c["score"] + 50 * (1 - overlap), 3)
        chosen.append(max(remaining, key=lambda c: c["discovery"]))
    return chosen, candidates


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--embed-profile", action="store_true")
    args = parser.parse_args()
    raw = SNAP.read_bytes()
    data = json.loads(raw)
    chosen, all_groups = rank(
        data["records"], datetime.fromisoformat(data["end"]), interests(args.embed_profile)
    )
    print(len(data["records"]), len(all_groups))
    for c in chosen:
        print(c)
        for i in c["ids"]:
            print(ascii(data["records"][i]["title"][:70]))
    result = dict(snapshot=hashlib.sha256(raw).hexdigest(), episodes=chosen, groups=all_groups)
    (ROOT / "semantic-preferences.json").write_text(json.dumps(result, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
