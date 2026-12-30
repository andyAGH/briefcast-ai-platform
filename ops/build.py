"""Build private Lambda ZIPs offline from the repository root."""

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

from ops.packaging import MODULES, STANDALONE, add_code, add_source_allowlist


def editorial_context():
    path = Path("local/editorial.json")
    if not path.exists():
        return {"facts": {}, "links": {}}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {k: data[k] for k in ("facts", "links")}


def package(module):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        add_code(archive, module)
        if "sources.daily" in MODULES.get(module, ()):
            add_source_allowlist(archive)
        if module in ("semantic", "review"):
            from tools.preferences import PROFILE, interests

            vectors = json.dumps(interests())
            if module == "semantic":
                archive.writestr("briefcast/profile.json", vectors)
            else:
                config = editorial_context()
                config.update(
                    profile=hashlib.sha256(vectors.encode()).hexdigest(),
                    preferences=PROFILE.read_text(encoding="utf8").splitlines(),
                )
                archive.writestr("review.json", json.dumps(config))
        elif module == "revision":
            archive.writestr("briefcast/notes.json", json.dumps(editorial_context()["facts"]))
        elif module == "autonomy":
            archive.write("local/research-notes.json", "briefcast/research.json")
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    available = (set(MODULES) | set(STANDALONE)) - {
        "research_stage",
        "script_stage",
        "polly_stage",
        "publish",
    }
    parser.add_argument("module", choices=sorted(available))
    module = parser.parse_args().module
    output = Path("local") / (module + ".zip")
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(package(module))


if __name__ == "__main__":
    main()
