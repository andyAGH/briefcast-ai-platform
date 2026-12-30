"""Technology RSS ingestion. No caller-supplied URLs or publication."""

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import urldefrag, urlsplit

from briefcast.sources import daily

_config = daily.source_config()
SOURCES = _config.get("sources", {})
HOSTS = _config.get("hosts", {})
# A feed description is not by itself a licence for downstream model processing.
LICENSE_REVIEW = {
    "Fedora": "check_by_sa",
    "CNCF": "check_linux_foundation",
    "Kubernetes": "check_by",
    "Diff": "check_by_sa",
    "EFF": "check_by",
}


def select(items, source, end):
    seen = set()
    for item in items:
        if not end - timedelta(hours=24) < item.published <= end:
            continue
        try:
            link = urldefrag(item.link).url
            url = urlsplit(link)
        except ValueError:
            continue
        if (
            url.scheme != "https"
            or url.netloc != HOSTS.get(source, urlsplit(SOURCES[source]).netloc)
            or len(link) > 4096
            or len(item.title) > 1024
            or link in seen
        ):
            continue
        seen.add(link)
        yield dict(
            topic="technology",
            article_id=hashlib.sha256(link.encode()).hexdigest(),
            source=source,
            summary_policy=LICENSE_REVIEW.get(source, "metadata_only"),
            feed_url=SOURCES[source],
            title=item.title,
            url=link,
            published_at=item.published.isoformat(),
            discovered_at=end.isoformat(),
        )


def run(table, end, fetch):
    if not SOURCES:
        raise RuntimeError("Missing ingestion allowlist in sources.json")
    counts = {}
    unique = set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for source, (items, info) in zip(SOURCES, pool.map(fetch, SOURCES)):
            rows = list(select(items, source, end))
            unique.update(row["article_id"] for row in rows)
            stats = counts[source] = dict(info, received=len(items), eligible=len(rows), inserted=0)
            stats["dated"] = sum(end - timedelta(hours=24) < a.published <= end for a in items)
            if table is None:
                continue
            for row in rows:
                try:
                    table.put_item(Item=row, ConditionExpression="attribute_not_exists(article_id)")
                    stats["inserted"] += 1
                except table.meta.client.exceptions.ConditionalCheckFailedException:
                    # An earlier invocation already saved this source URL.
                    pass
    failed = sum("error" in v for v in counts.values())
    return dict(
        status="failed" if failed == len(counts) else "partial" if failed else "ok",
        end_utc=end.isoformat(),
        article_ids=sorted(unique),
        unique=len(unique),
        sources=counts,
    )


def handler(event, context):
    import boto3

    if event == {"action": "preview"}:
        return run(None, datetime.now(UTC), lambda name: daily.fetch(name, SOURCES))
    if event != {"action": "crawl"}:
        raise ValueError("Expected explicit crawl action")
    return run(
        boto3.resource("dynamodb").Table(os.environ["TABLE"]),
        datetime.now(UTC),
        lambda name: daily.fetch(name, SOURCES),
    )
