"""Read approved RSS metadata and validate feed input."""

import html
import http.client as client
import ipaddress
import json
import re
import socket
import urllib.request as http
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit


def source_config():
    """Use the packaged allowlist on Lambda and private local settings in development."""
    path = Path(__file__).resolve().parents[1] / "sources.json"
    if not path.exists():
        path = Path(__file__).resolve().parents[3] / "local" / "sources.json"
    if not path.exists():
        return {}  # Offline imports and tests need no publisher access.
    return json.loads(path.read_text(encoding="utf-8-sig"))


FEEDS = source_config().get("daily", {})


@dataclass(frozen=True)
class Article:
    source: str
    title: str
    link: str
    published: datetime


class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def require_public_https(url):
    """Check operator-configured destinations before opening a request."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.port not in (None, 443)
    ):
        raise ValueError("Expected a public HTTPS destination")
    addresses = socket.getaddrinfo(parts.hostname, 443)
    if not addresses:
        raise ValueError("No public address")
    for addr in addresses:
        ip = ipaddress.ip_address(addr[4][0])
        if not ip.is_global or ip.is_multicast:
            raise ValueError("Non-public address")


class _RSSBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        # Reject declarations at parse time, regardless of the document encoding.
        raise ValueError("RSS document types are not supported")


def rss_items(body):
    if len(body) > 4_000_000:
        raise ValueError("Oversized feed")
    parser = ET.XMLParser(target=_RSSBuilder())
    return ET.fromstring(body, parser=parser).findall("./channel/item")


def parse(source, body):
    return _articles(source, rss_items(body))


def _articles(source, nodes):
    articles = []
    rejected = 0
    for item in nodes:
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
            title = html.unescape(item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title or not link.startswith("https://") or not stamp.tzinfo:
                raise ValueError
            articles.append(Article(source, title, link, stamp.astimezone(UTC)))
        except (TypeError, ValueError, OverflowError):
            rejected += 1
    return articles, rejected


def fetch(source, feeds=None):
    try:
        url = (FEEDS if feeds is None else feeds)[source]
        require_public_https(url)
        req = http.Request(url, headers={"User-Agent": "BriefCastAI/0.1 personal RSS reader"})
        with http.build_opener(NoRedirect).open(req, timeout=12) as response:
            body = response.read(4_000_001)
        nodes = rss_items(body)
        items, rejected = _articles(source, nodes)
        info = {
            "rejected": rejected,
            "descriptions": sum(
                bool(
                    re.sub(
                        r"<[^>]+>", "", html.unescape(node.findtext("description") or "")
                    ).strip()
                )
                for node in nodes
            ),
        }
        if not items:
            info["error"] = "EmptyOrUnsupportedFeed"
        if source in ("EFF", "Diff", "Kubernetes"):
            # Measure syndicated text availability without writing any prose.
            info["encoded_bodies"] = sum(
                bool(node.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"))
                for node in nodes
            )

            def word_count(node):
                text = (
                    node.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                    or node.findtext("description")
                    or ""
                )
                return len(re.sub(r"<[^>]+>", " ", text).split())

            info["over_250_words"] = sum(word_count(node) >= 250 for node in nodes)
        return items, info
    except (OSError, ValueError, ET.ParseError, client.HTTPException) as exc:
        return [], {"error": type(exc).__name__, "status": getattr(exc, "code", None)}
