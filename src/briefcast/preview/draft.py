"""Local keyword baseline. The scheduled pipeline uses semantic ranking."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from briefcast.sources.daily import FEEDS, fetch

# A theme can contain many events. Match specific phrases before broad terms.
RULES = {
    "Customer data": r"breach|cyberattack|data leak|customer data|cyber attack",
    "Chips and AI": r"chip export|export controls|nvidia|accelerator|semiconductor|openai|anthropic|chatgpt|deepmind|gemini|llm",
    "Everyday apps": r"gmail|google pay|apple pay|pdfs and epubs|whatsapp|google maps|ios update|android update",
    "Gaming hardware": r"ps5|playstation|xbox|path tracing|steam deck|nintendo",
}
STOP = set(
    "and for the new from with that some says warns this could will over how into has more".split()
)


def tokens(title):
    return set(re.findall(r"[a-z0-9]{3,}", title.lower())) - STOP


def similar(a, b):
    left, right = tokens(a.title), tokens(b.title)
    shared = left & right
    # Different reporting on a named incident can share very few words.
    if shared & {"vodafone", "rogers"} and all(
        re.search(r"breach|cyberattack|data leak", t.title, re.I) for t in (a, b)
    ):
        return True
    return len(shared) >= 3 and len(shared) / len(left | right) >= 0.20


def cluster(articles, end):
    groups = {}
    seen = set()
    for article in sorted(articles, key=lambda a: (a.published, a.link), reverse=True):
        if not end - timedelta(days=1) < article.published <= end:
            continue
        if article.link in seen:
            continue
        seen.add(article.link)
        if re.search(r"price cut|save up to", article.title, re.I):
            continue
        for theme, pattern in RULES.items():
            if not re.search(pattern, article.title, re.I):
                continue
            events = groups.setdefault(theme, {})
            event = next((key for key, rows in events.items() if similar(rows[0], article)), None)
            if event is None:
                event = f"story-{len(events) + 1}"
            events.setdefault(event, []).append(article)
            break
    # One headline alone is insufficient for a themed episode.
    return {k: groups[k] for k in RULES if len(groups.get(k, {})) >= 2}


def run(mode, now=None):
    if not FEEDS:
        raise RuntimeError("Configure daily feeds in local/sources.json")
    now = now or datetime.now(UTC)
    folder = Path(__file__).resolve().parents[3] / "local"
    folder.mkdir(exist_ok=True)
    dest = folder / (f"daily-{now.date()}.json" if mode == "daily" else "preview.json")
    if mode == "daily" and dest.exists():
        print("Already generated", dest)
        return
    stats, articles = {}, []
    with ThreadPoolExecutor(6) as pool:
        for source, (items, info) in zip(FEEDS, pool.map(fetch, FEEDS)):
            recent = [a for a in items if now - timedelta(days=1) < a.published <= now]
            stats[source] = dict(info, recent=len(recent))
            articles.extend(recent)
    print(stats)
    if not articles and any("error" in info for info in stats.values()):
        raise RuntimeError("Incomplete input. Retry later.")
    episodes = {}
    for theme, events in cluster(articles, now).items():
        episodes[theme] = {}
        for event, rows in events.items():
            episodes[theme][event] = [
                dict(source=a.source, url=a.link, published=a.published.isoformat()) for a in rows
            ]
            print(theme, event, [a.source for a in rows])
    result = dict(end=now.isoformat(), sources=stats, episodes=episodes)
    temp = dest.with_suffix(".tmp")
    temp.write_text(json.dumps(result, indent=2), encoding="utf8")
    temp.replace(dest)
    print(dest)
