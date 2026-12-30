"""Draft privately from editor-reviewed evidence. Never submit raw source pages."""

import argparse
import hashlib
import json
import re

from tools.compare import ROOT
from tools.editor import MODEL

SYSTEM = """Write a concise, engaging English radio briefing for one technology listener on December 28, 2026.
Use only the two supplied editorial fact sheets. Attribute each to its publisher or first party.
Write original spoken prose. No quotes, invented examples presented as real, advice, promotional copy,
stage directions, music, headings inside prose or unsupported detail. Lead with a concrete question or
contrast specific to today's stories. Keep technical explanations accessible. Preserve uncertainty.
No sensational predictions. Give each story its own short paragraph and connect them with a natural pivot.
Finish with an original, concrete observation grounded in the two reports, explicitly labelled as analysis.
Return exactly a JSON object with five nonempty string values: title, opening, first, second, analysis.
No markdown. First corresponds to the first source only, second to the second. Target 3 to 5 minutes (450 to 500 spoken words). Spend most of the time on analysis.
Use journalistic analysis. Explain industry background, competing perspectives, wider market implications
and one development to watch when supported by the evidence. Attribute positions. Distinguish possible
outcomes from reported facts. Avoid fictional scenarios. Never pad thin evidence. Keep narration below 2900 characters for one Polly request.
Do not include the words BriefCast analysis in analysis; the renderer adds that label."""


def validate(obj):
    for k in ("title", "opening", "first", "second", "analysis"):
        if (
            not isinstance(obj.get(k), str)
            or not obj[k].strip()
            or re.search(r"https?://|<[^>]+>", obj[k])
        ):
            raise ValueError("Invalid draft field: " + k)
    return {k: obj[k].strip() for k in ("title", "opening", "first", "second", "analysis")}


def call(client, payload):
    if len((SYSTEM + payload).encode()) > 4000:
        raise ValueError("Input over budget")
    r = client.converse(
        modelId=MODEL,
        system=[dict(text=SYSTEM)],
        messages=[dict(role="user", content=[dict(text=payload)])],
        inferenceConfig=dict(maxTokens=4500, temperature=0.25),
    )
    usage = r["usage"]
    text = "".join(b.get("text", "") for b in r["output"]["message"]["content"])
    return dict(
        usage=usage,
        stop=r["stopReason"],
        text=text,
        usd=(usage["inputTokens"] * 0.08 + usage["outputTokens"] * 0.35) / 1e6,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()

    def read(name):
        return json.loads((ROOT / name).read_text(encoding="utf8"))

    facts = read("reviewed-notes.json")
    audit = read("extraction.json")
    if facts["snapshot"] != read("combined-review.json")["snapshot"] or len(facts["notes"]) != 3:
        raise ValueError("Unreviewed selection")
    for key, fp in facts["fingerprints"].items():
        if audit[key].get("fingerprint") != fp:
            raise ValueError("Review the changed page before generating")
    client = None
    drafts = []
    for i, notes in enumerate(facts["notes"], 1):
        payload = json.dumps([dict(source=n[0], facts=n[2]) for n in notes])
        key = hashlib.sha256((MODEL + SYSTEM + payload).encode()).hexdigest()
        cache = ROOT / f"speech-draft-{key}.json"
        if not cache.exists():
            if not args.live:
                raise SystemExit("No matching cache. --live requires approved Bedrock use.")
            if client is None:
                import boto3
                from botocore.config import Config

                session = boto3.Session(profile_name="briefcast")
                if session.region_name != "ap-south-1":
                    raise ValueError("Unexpected AWS region")
                client = session.client(
                    "bedrock-runtime",
                    config=Config(retries={"total_max_attempts": 1}, read_timeout=120),
                )
            cache.write_text(json.dumps(call(client, payload)), encoding="utf8")
        result = read(cache.name)
        print(i, result["usage"], result["usd"], result["stop"], flush=True)
        if result["stop"] != "end_turn":
            raise ValueError("Draft incomplete")
        raw = result["text"].strip().removeprefix("```json").removesuffix("```").strip()
        drafts.append(
            dict(
                **validate(json.loads(raw)),
                sources=[n[:2] for n in notes],
                cost=result["usd"],
                usage=result["usage"],
                cache=key,
            )
        )
    (ROOT / "script-drafts.json").write_text(json.dumps(drafts, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
