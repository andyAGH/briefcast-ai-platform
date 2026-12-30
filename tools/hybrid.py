"""Offline editorial comparison with the frozen collection clock."""

import hashlib
import json
import re
from datetime import datetime, timedelta

from briefcast.preview.draft import cluster
from briefcast.ranking.similarity import cosine, group
from briefcast.sources.daily import Article
from tools.compare import ROOT, SNAP

# Priorities are editorial assumptions. Scores range from zero to one.
BEATS = [
    (
        "AI and silicon",
        1,
        r"chip export|semiconductor|nvidia|accelerator|openai|anthropic|chatgpt|gemini|llm|deepmind",
    ),
    ("Security and privacy", 0.85, r"breach|cyber|malware|ransomware|privacy|phishing"),
    (
        "Apps and devices",
        0.9,
        r"gmail|google pay|apple pay|iphone|android|airtag|whatsapp|ios update",
    ),
    ("Experimental computing", 0.75, r"ps5|xbox|windows|linux|dos95|path tracing|steam deck"),
    ("Startups", 0.70, r"startups?|funding|acquisition"),
    ("Science and engineering", 0.65, r"fusion|robotics|drones|manufacturing|quantum"),
]
WEIGHTS = (30, 25, 20, 15, 10)
HIGH = r"breach|cyberattack|malware|export|guardrails|safeguards|data leak|recall"
LOW = r"rumor|leaker|review|roundup|best |years ago|top \w+|word of the year"


def rank(rows, scores, end, diversify=True):
    eligible = [
        i
        for i, a in enumerate(rows)
        if end - timedelta(days=1) < a.published <= end
        and not re.search("price cut|save up to", a.title, re.I)
    ]
    # A similar headline from the same publication may be a recurring column.
    events = []
    for i in eligible:
        for event in events:
            if all(rows[i].source != rows[j].source and scores[i][j] >= 0.55 for j in event):
                event.append(i)
                break
        else:
            events.append([i])
    beats = {}
    for event in events:
        text = " ".join(rows[i].title for i in event)
        name, priority = next(
            ((n, p) for n, p, r in BEATS if re.search(r, text, re.I)), ("Other", 0.35)
        )
        beats.setdefault(name, []).append(dict(ids=event, priority=priority))
    ranked = {}
    for name, items in beats.items():
        for e in items:
            ids = e["ids"]
            text = " ".join(rows[i].title for i in ids)
            impact = (
                1 if re.search(HIGH, text, re.I) else 0.25 if re.search(LOW, text, re.I) else 0.55
            )
            age = (end - max(rows[i].published for i in ids)).total_seconds() / 86400
            # Use another event for coherence so repeated coverage cannot inflate it.
            affinity = max(
                (scores[i][j] for i in ids for f in items if f is not e for j in f["ids"]),
                default=0,
            )
            factors = [e["priority"], impact, 1 - age, float(len(ids) > 1), max(0, affinity)]
            e["points"] = [round(w * v, 3) for w, v in zip(WEIGHTS, factors)]
            e["score"] = round(sum(e["points"]), 2)
            e["selected"] = False
        items.sort(key=lambda e: -e["score"])
        if name != "Other" and len(items) >= 2:
            ranked[name] = sum(e["score"] for e in items[:2]) / 2
    for name in sorted(ranked, key=ranked.get, reverse=True)[:4]:
        chosen = beats[name][:3]
        publishers = {rows[i].source for e in chosen for i in e["ids"]}
        if diversify and len(publishers) == 1:
            for candidate in beats[name][3:]:
                if chosen[-1]["score"] - candidate["score"] > 5:
                    break
                if any(rows[i].source not in publishers for i in candidate["ids"]):
                    chosen[-1] = candidate
                    candidate["diversity_pick"] = True
                    break
        for e in chosen:
            e["selected"] = True
    return beats


def main():
    raw = SNAP.read_bytes()
    data = json.loads(raw)
    end = datetime.fromisoformat(data["end"])
    rows, vectors = [], []
    for item in data["records"]:
        vectors.append(item.pop("vector"))
        item["published"] = datetime.fromisoformat(item["published"])
        rows.append(Article(**item))
    scores = [[cosine(a, b) for b in vectors] for a in vectors]
    keyword = {
        name: [rows.index(a) for ev in events.values() for a in ev]
        for name, events in cluster(rows, end).items()
    }
    ids = [i for i, a in enumerate(rows) if not re.search("price cut|save up to", a.title, re.I)]
    semantic = {
        f"Group {j + 1}": g
        for j, g in enumerate([g for g in group(ids, scores, 0.20) if len(g) >= 3][:4])
    }
    beats = rank(rows, scores, end)
    hybrid = {
        name: [i for e in items if e["selected"] for i in e["ids"]]
        for name, items in beats.items()
        if items[0]["selected"]
    }
    methods = dict(Keyword=keyword, Semantic=semantic, Hybrid=hybrid)

    def sources(indices):
        return {rows[i].source for i in indices}

    for method, groups in methods.items():
        links = [i for g in groups.values() for i in g]
        print(
            method,
            len(links),
            len(sources(links)),
            sum(len(sources(g)) > 1 for g in groups.values()),
            groups,
        )
    for name, items in beats.items():
        print(name, [(e["ids"], e["score"]) for e in items[:5]])
    report = dict(
        snapshot=hashlib.sha256(raw).hexdigest(),
        end=str(end),
        methods=methods,
        beats=beats,
        articles=[vars(a) for a in rows],
    )
    (ROOT / "hybrid-report.json").write_text(
        json.dumps(report, default=str, indent=2), encoding="utf8"
    )


if __name__ == "__main__":
    main()
