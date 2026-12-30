"""Compare a preference-informed Bedrock review with both frozen baselines."""

import argparse
import hashlib
import json
from datetime import datetime
from itertools import combinations

from briefcast.ranking.similarity import cosine
from tools.compare import ROOT, SNAP
from tools.editor import MODEL, SYSTEM, audit, invoke, validate
from tools.preferences import PROFILE, interests, rank


def inputs(raw, semantic, previous):
    digest = hashlib.sha256(raw).hexdigest()
    if any(b["snapshot"] != digest for b in (semantic, previous)):
        raise ValueError("Snapshot mismatch")
    data = json.loads(raw)
    rows = data["records"]
    chosen, groups = rank(rows, datetime.fromisoformat(data["end"]), interests())
    if chosen != semantic["episodes"] or groups != semantic["groups"]:
        raise ValueError("Preference rankings changed")
    # Never send URLs, vectors or the independent editor output to Bedrock.
    pairs = [
        [i, j]
        for i, j in combinations(range(len(rows)), 2)
        if rows[i]["source"] != rows[j]["source"]
        and cosine(rows[i]["vector"], rows[j]["vector"]) >= 0.55
    ]
    request = dict(
        instructions="""Use the ranked semantic groups as guidance. Score reflects preference,
recency, coverage and coherence. A group can contain distinct events. Prioritize top matches
when newsworthy, allow discoveries from anywhere in the list. Prefer varied themes and publishers.
Do not invent links between unrelated stories. For each probable duplicate pair that reports
one event, include both IDs in ONE event or omit both. Do not repeat the event elsewhere.
Each episode needs two or more separate news events. No invented details or certainty.""",
        end=data["end"],
        interests=PROFILE.read_text(encoding="utf8").splitlines(),
        preferred=[g["ids"] for g in chosen],
        probable_duplicates=pairs,
        ranked=[dict(ids=g["ids"], score=g["score"], interest=g["interest"]) for g in groups],
        headlines=[
            dict(id=i, publisher=r["source"], published=r["published"], title=r["title"])
            for i, r in enumerate(rows)
        ],
    )
    return digest, rows, request


def panels(review):
    return [[i for e in ep["events"] for i in e["ids"]] for ep in review["episodes"]]


def measure(groups, rows):
    pubs = [{rows[i]["source"] for i in g} for g in groups]
    return dict(
        links=len(set().union(*groups)),
        publishers=len(set().union(*pubs)),
        multi=sum(len(p) > 1 for p in pubs),
    )


def compare(review, semantic, previous, rows, pairs):
    picked = validate(review, len(rows))
    flags = audit(review, rows)
    events = [e["ids"] for ep in review["episodes"] for e in ep["events"]]
    for i, j in pairs:
        if picked.intersection([i, j]) and not any(i in e and j in e for e in events):
            flags.append(dict(issue="split or missing paired coverage", ids=[i, j]))
    methods = dict(
        semantic=[g["ids"] for g in semantic["episodes"]],
        independent=panels(previous),
        combined=panels(review),
    )
    metrics = {}
    for name, groups in methods.items():
        ids = set().union(*groups)
        metrics[name] = dict(
            **measure(groups, rows),
            shared=sorted(picked & ids),
            added=sorted(picked - ids),
            dropped=sorted(ids - picked),
        )
    return dict(episodes=review["episodes"], flags=flags, methods=methods, metrics=metrics)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()

    def read(name):
        return json.loads((ROOT / name).read_text(encoding="utf8"))

    semantic = read("semantic-preferences.json")
    previous = read("editorial-review.json")
    digest, rows, request = inputs(SNAP.read_bytes(), semantic, previous)
    payload = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha256((MODEL + SYSTEM + payload).encode()).hexdigest()
    cache = ROOT / f"combined-{key}.json"
    if not cache.exists():
        if not args.live:
            raise SystemExit("No cached response. --live makes one billable request.")
        cache.write_text(json.dumps(invoke(payload)), encoding="utf8")
    result = read(cache.name)
    if result["stop"] != "end_turn":
        raise ValueError("Incomplete response")
    answer = json.loads(
        result.pop("text").strip().removeprefix("```json").removesuffix("```").strip()
    )
    report = compare(answer, semantic, previous, rows, request["probable_duplicates"])
    report.update(result, snapshot=digest, request=key)
    (ROOT / "combined-review.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print("Saved local/combined-review.json")


if __name__ == "__main__":
    main()
