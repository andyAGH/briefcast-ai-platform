"""Operator-run deployment for a reviewed evidence folder. Never publishes."""

import argparse

from ops.packaging import add_code, add_source_allowlist


def main():
    args = argparse.ArgumentParser()
    args.add_argument("stage", choices=("research", "script", "narrate"))
    args.add_argument("--folder", required=True)
    args.add_argument("--approve-narration", action="store_true")
    opts = args.parse_args()
    import base64
    import hashlib
    import io
    import json
    import time
    import zipfile
    from pathlib import Path

    import boto3

    s = boto3.Session(profile_name="briefcast")
    a = s.client("sts").get_caller_identity()
    if s.region_name != "ap-south-1" or ":assumed-role/" not in a["Arn"]:
        raise SystemExit("Check profile")
    lam = s.client("lambda")

    region = s.region_name
    from concurrent.futures import ThreadPoolExecutor

    from botocore.config import Config

    iam = s.client("iam")
    work = Path(opts.folder)
    work.mkdir(exist_ok=True)

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    def call(stage, event):
        client = s.client(
            "lambda", config=Config(read_timeout=200, retries={"total_max_attempts": 1})
        )
        r = client.invoke(
            FunctionName="briefcast-technology-" + stage, Payload=json.dumps(event).encode()
        )
        v = json.load(r["Payload"])
        if "FunctionError" in r:
            raise RuntimeError(v["errorType"])
        return v

    def deploy(stage, mod, asset, data):
        name = "briefcast-technology-" + stage
        statement = {
            "research": dict(
                Action="dynamodb:Query",
                Resource=s.resource("dynamodb").Table("briefcast-articles").table_arn,
                Condition={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["technology"]}},
            ),
            "script": dict(
                Action="bedrock:InvokeModel",
                Resource="arn:aws:bedrock:ap-south-1::foundation-model/qwen.qwen3-235b-a22b-2507-v1:0",
            ),
            "narrate": dict(
                Action="polly:SynthesizeSpeech",
                Resource="*",
                Condition={"StringEquals": {"aws:RequestedRegion": region}},
            ),
        }[stage]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            if stage == "research":
                add_source_allowlist(z)
            add_code(z, mod)
            z.writestr("briefcast/" + asset + ".json", json.dumps(data))
        try:
            role = iam.create_role(
                RoleName=name,
                AssumeRolePolicyDocument=json.dumps(
                    dict(
                        Version="2012-10-17",
                        Statement=[
                            dict(
                                Effect="Allow",
                                Principal={"Service": "lambda.amazonaws.com"},
                                Action="sts:AssumeRole",
                            )
                        ],
                    )
                ),
            )["Role"]["Arn"]
        except iam.exceptions.EntityAlreadyExistsException:
            role = iam.get_role(RoleName=name)["Role"]["Arn"]
        iam.put_role_policy(
            RoleName=name,
            PolicyName="EditionStage",
            PolicyDocument=json.dumps(
                dict(Version="2012-10-17", Statement=[dict(statement, Effect="Allow")])
            ),
        )
        for attempt in range(7):
            try:
                lam.create_function(
                    FunctionName=name,
                    Runtime="python3.13",
                    Role=role,
                    Handler="briefcast." + mod + ".handler",
                    Code={"ZipFile": buf.getvalue()},
                    Timeout=180,
                    MemorySize=256,
                )
                lam.get_waiter("function_active_v2").wait(FunctionName=name)
                break
            except lam.exceptions.InvalidParameterValueException:
                if attempt == 6:
                    raise
                time.sleep(4)
            except lam.exceptions.ResourceConflictException:
                cfg = lam.get_function_configuration(FunctionName=name)
                if cfg["Role"] != role or cfg["Handler"] != f"briefcast.{mod}.handler":
                    raise RuntimeError("Unexpected handler or execution role")
                lam.update_function_code(
                    FunctionName=name, ZipFile=buf.getvalue(), RevisionId=cfg["RevisionId"]
                )
                lam.get_waiter("function_updated_v2").wait(FunctionName=name)
                break
        if (
            lam.get_function_configuration(FunctionName=name)["CodeSha256"]
            != base64.b64encode(hashlib.sha256(buf.getvalue()).digest()).decode()
        ):
            raise RuntimeError("Lambda package checksum mismatch")
        print(stage, "deployed", flush=True)

    if opts.stage == "research":
        packet = json.loads((work / "evidence.json").read_text())
        deploy("research", "research_stage", "evidence", packet)
        episodes = call("research", dict(snapshot=packet["snapshot"]))
        for ep in episodes:
            print("Evidence checks", len(ep["checks"]))
            ep["digest"] = sha(json.dumps(ep, sort_keys=True).encode())
        (work / "briefs.json").write_text(json.dumps(dict(enumerate(episodes, 1)), indent=2))
    if opts.stage == "script":
        briefs = json.loads((work / "briefs.json").read_text())
        if not all(c["state"] == "matched" for ep in briefs.values() for c in ep["checks"]):
            raise SystemExit("Recheck source records")
        deploy("script", "script_stage", "briefs", briefs)

        def draft(n):
            key = briefs[n]["digest"]
            dest = work / f"draft-{n}.json"
            if not dest.exists():
                r = call("script", dict(number=n, digest=key))
                dest.write_text(json.dumps(r, indent=2))
            r = json.loads(dest.read_text())
            if key != r["digest"]:
                raise ValueError("Script references the wrong research packet")
            print(n, len(r["text"].split()), r["usage"], flush=True)

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(draft, briefs))
    if opts.stage == "narrate":
        if not opts.approve_narration:
            raise SystemExit("Review scripts first")
        from briefcast.delivery.audio_tools import chunks, frames

        pieces = {}
        order = {}
        for n in range(1, len(json.loads((work / "briefs.json").read_text())) + 1):
            text = (work / f"reviewed-{n}.txt").read_text(encoding="utf-8-sig")
            order[n] = []
            for block in chunks(text):
                key = sha(block.encode())
                pieces[key] = block
                order[n].append(key)
        print("chunks", len(pieces), flush=True)
        deploy("narrate", "polly_stage", "approved", pieces)

        def render(key):
            path = work / (key + ".mp3")
            if not path.exists():
                response = call("narrate", dict(key=key))
                data = base64.b64decode(response["audio"])
                frames(data)
                path.write_bytes(data)
                path.with_suffix(".count").write_text(str(response["characters"]))
            return frames(path.read_bytes())

        with ThreadPoolExecutor(2) as pool:
            parts = dict(zip(pieces, pool.map(render, pieces)))
        for n, keys in order.items():
            data = b"".join(parts[k][0] for k in keys)
            _, ms = frames(data)
            print(n, ms, flush=True)
            (work / f"episode-{n}.mp3").write_bytes(data)
        print("characters", sum(int((work / (k + ".count")).read_text()) for k in pieces))


if __name__ == "__main__":
    main()
