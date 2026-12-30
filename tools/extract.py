"""One-off personal-use extraction for the reviewed BriefCast selection."""

import hashlib
import json
import re
import time
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from urllib.robotparser import RobotFileParser

from briefcast.sources.daily import NoRedirect, require_public_https, source_config
from tools.compare import ROOT, SNAP

PAGES = source_config().get("pages", {})
AGENT = "BriefCastAI/0.1"


def get(url):
    if url not in PAGES and url not in {
        "https://" + urlsplit(x).hostname + "/robots.txt" for x in PAGES
    }:
        raise ValueError("Unreviewed destination")
    require_public_https(url)
    request = Request(url, headers={"User-Agent": AGENT})
    with build_opener(NoRedirect).open(request, timeout=12) as response:
        body = response.read(4000001)
        if len(body) > 4000000 or response.status != 200:
            raise ValueError("Invalid response")
        return body.decode("utf8", "replace")


class Body(HTMLParser):
    def __init__(self, section):
        super().__init__()
        self.section = section
        self.depth = 0
        self.lines = []
        self.current = None
        self.finished = False

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        if self.depth and ("article-callout" in classes or "related-articles" in classes):
            self.finished = True
            self.depth = 0
        if tag == "div" and not self.finished and (self.depth or self.section in classes):
            self.depth += 1
        if self.depth and tag in ("p", "li") and self.current is None:
            self.block = tag
            self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if self.current is not None and tag == self.block:
            line = " ".join("".join(self.current).split())
            if line and not line.startswith(
                ("On December 15th, join", "Related Articles", "FTC:", "More on", "Read more:")
            ):
                self.lines.append(line)
            self.current = None
        if tag == "div" and self.depth:
            self.depth -= 1
            if not self.depth:
                self.finished = True


def extract(body, section):
    if re.search(
        r'isAccessibleForFree["\s:]+false|subscribe to (continue|keep) reading|unlock this article',
        body,
        re.I,
    ):
        raise ValueError("Access restriction")
    parser = Body(section)
    parser.feed(re.sub(r"(?is)<(script|style|aside|nav|footer)\b.*?</\1>", "", body))
    if not parser.finished or len(parser.lines) < 4:
        raise ValueError("Incomplete article container")
    return parser.lines


def main():
    review = json.loads((ROOT / "combined-review.json").read_text())
    raw = SNAP.read_bytes()
    if hashlib.sha256(raw).hexdigest() != review["snapshot"]:
        raise ValueError("Snapshot mismatch")
    records = json.loads(raw)["records"]
    report = {}
    robots = {}
    for episode in review["episodes"]:
        for event in episode["events"]:
            for i in event["ids"]:
                url = records[i]["link"]
                if url not in PAGES:
                    report[i] = dict(status="withheld", url=url)
                    continue
                try:
                    host = urlsplit(url).hostname
                    if host not in robots:
                        parser = RobotFileParser()
                        parser.parse(get("https://" + host + "/robots.txt").splitlines())
                        robots[host] = parser
                    if not robots[host].can_fetch(AGENT, url):
                        raise ValueError("Blocked")
                    time.sleep(max(1, robots[host].crawl_delay(AGENT) or 0))
                    lines = extract(get(url), PAGES[url])
                    report[i] = dict(
                        status="parsed",
                        url=url,
                        paragraphs=len(lines),
                        words=len(" ".join(lines).split()),
                        fingerprint=hashlib.sha256("\n".join(lines).encode()).hexdigest(),
                    )
                    print(i, report[i]["words"], "words", len(lines), "text blocks")
                except (OSError, ValueError) as e:
                    print(i, type(e).__name__)
                    report[i] = dict(status="failed", url=url)
    (ROOT / "extraction.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
