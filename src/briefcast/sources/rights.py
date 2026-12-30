"""Retrieve article-level licensed evidence only from configured RSS endpoints."""

import html
import re
import time
import urllib.request as http
import xml.etree.ElementTree as ET
from http.client import HTTPException
from urllib.parse import urldefrag, urlsplit

from briefcast.sources.daily import NoRedirect, require_public_https, rss_items
from briefcast.sources.ingestion import SOURCES


def licensed_items(raw):
    for node in rss_items(raw):
        # A feed-wide copyright notice cannot establish an individual article's terms.
        licences = [c.text or "" for c in node if c.tag.endswith("}license")]
        if len(licences) != 1:
            continue
        licence = urlsplit(licences[0].strip())
        if (
            licence.scheme != "https"
            or licence.netloc != "creativecommons.org"
            or licence.path.rstrip("/") != "/licenses/by/4.0"
        ):
            continue
        encoded = next((c.text for c in node if c.tag.endswith("}encoded")), None)
        text = encoded or node.findtext("description") or ""
        text = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", text)).split())
        if len(text.split()) < 80 or re.search(
            "all rights reserved|except where|unless otherwise", text, re.I
        ):
            continue
        yield (
            urldefrag(node.findtext("link") or "").url,
            node.findtext("title"),
            text[:2200],
            licences[0],
            node.findtext("author"),
        )


def supplement(rows, notes):
    # Only publishers designated for item-level licence checks. Never fetch story links.
    for source in ("EFF", "Kubernetes"):
        targets = {
            r["url"]: r
            for r in rows
            if r["source"] == source
            and r.get("summary_policy") == "check_by"
            and r["article_id"] not in notes
        }
        if not targets:
            continue
        try:
            require_public_https(SOURCES[source])
            with http.build_opener(NoRedirect).open(SOURCES[source], timeout=7) as response:
                raw = response.read(4_000_001)
            for link, title, text, licence, author in licensed_items(raw):
                row = targets.get(link)
                if row and title == row["title"]:
                    notes[row["article_id"]] = dict(
                        title=title, origin=author or source, note=text, licence=licence, url=link
                    )
        except (OSError, ValueError, ET.ParseError, HTTPException):
            continue


def reference_matches(page, anchors):
    """Exclude obsolete dates, scripts and styles before checking required facts."""
    page = re.sub(r"(?is)<(script|style|del|s|strike)\b[^>]*>.*?</\1>", " ", page)
    text = " ".join(html.unescape(re.sub("<[^>]+>", " ", page)).casefold().split())
    return bool(anchors) and all(anchor.casefold() in text for anchor in anchors)


def refresh(notes, selected):
    """Use only packaged HTTPS references. Never follow a model-supplied link."""
    for key in selected:
        if key not in notes:
            continue
        record = notes[key]
        url = record["url"]
        try:
            require_public_https(url)
        except (OSError, ValueError):
            del notes[key]
            continue
        try:
            with http.build_opener(NoRedirect).open(url, timeout=8) as response:
                raw = response.read(1500001)
            if len(raw) <= 1500000 and reference_matches(raw.decode(), record.get("anchors")):
                record["availability"] = "live"
                continue
        except (OSError, ValueError, HTTPException) as exc:
            # Only a transport failure may use a recently checked copy. A changed page fails.
            if (
                getattr(exc, "code", None) not in (404, 410)
                and 0 <= time.time() - record.get("checked_at", 0) < 21600
            ):
                record["availability"] = "cached"
                continue
        del notes[key]
