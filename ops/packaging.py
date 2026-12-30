"""Private configuration shared by the Lambda packaging scripts."""

import json
from pathlib import Path


def add_source_allowlist(archive, path=Path("local/sources.json")):
    """Bundle only the cloud allowlist. Local feeds and reviewed pages stay on disk."""
    settings = json.loads(path.read_text(encoding="utf-8-sig"))
    if not settings.get("sources"):
        raise ValueError("Configure cloud sources before packaging")
    data = {"sources": settings["sources"], "hosts": settings.get("hosts", {})}
    archive.writestr("briefcast/sources.json", json.dumps(data))


# These explicit lists keep experiments and operator settings out of Lambda ZIPs.
SOURCES = ("sources.daily", "sources.ingestion")
EMBED = (*SOURCES, "ranking.embed")
RANKING = (*EMBED, "ranking.similarity", "ranking.semantic")
EDITORIAL = (*RANKING, "editorial.models")
MODULES = {
    "ingestion": SOURCES,
    "embed": EMBED,
    "semantic": RANKING,
    "revision": (*EDITORIAL, "editorial.review", "editorial.verify", "editorial.revision"),
    "autonomy": (*EDITORIAL, "sources.rights", "editorial.autonomy"),
    "release": ("delivery.audio_tools", "delivery.release"),
    "research_stage": (*RANKING, "manual.research_stage"),
    "script_stage": ("manual.script_stage",),
    "polly_stage": ("manual.polly_stage",),
}
STANDALONE = {
    "private_feed": "delivery",
    "review": "editorial",
    "publish": "manual",
    "workflow": "pipeline",
}


def add_code(archive, module):
    """Preserve deployed handler names while keeping production code in subpackages."""
    root = Path("src/briefcast")
    if module in STANDALONE:
        archive.write(root / STANDALONE[module] / f"{module}.py", f"{module}.py")
        return
    modules = MODULES[module]
    archive.write(root / "__init__.py", "briefcast/__init__.py")
    for package in sorted({name.split(".")[0] for name in modules}):
        archive.write(root / package / "__init__.py", f"briefcast/{package}/__init__.py")
    for name in modules:
        path = name.replace(".", "/") + ".py"
        archive.write(root / path, "briefcast/" + path)
    archive.writestr(f"briefcast/{module}.py", f"from briefcast.{modules[-1]} import handler\n")
