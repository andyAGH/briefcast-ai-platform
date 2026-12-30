import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from ops.packaging import MODULES, STANDALONE, add_code, add_source_allowlist


class PackagingTests(unittest.TestCase):
    def test_cloud_only(self):
        cloud = {
            "sources": {"News": "https://news.invalid/feed"},
            "hosts": {"News": "news.invalid"},
        }
        path = Mock()
        path.read_text.return_value = json.dumps(
            dict(cloud, daily={"private": "local"}, pages={"private": "test"})
        )
        with ZipFile(io.BytesIO(), "w") as archive:
            add_source_allowlist(archive, path)
            self.assertEqual(archive.namelist(), ["briefcast/sources.json"])
            self.assertEqual(json.loads(archive.read("briefcast/sources.json")), cloud)

    def test_no_sources(self):
        path = Mock()
        path.read_text.return_value = "{}"
        with self.assertRaises(ValueError):
            add_source_allowlist(Mock(), path)

    def test_isolated_handler_imports(self):
        # Do not let an installed checkout mask a missing module in a Lambda ZIP.
        with tempfile.TemporaryDirectory() as tmp:
            packages = {}
            for name in (*MODULES, *STANDALONE):
                directory = Path(tmp) / name
                buffer = io.BytesIO()
                with ZipFile(buffer, "w") as archive:
                    add_code(archive, name)
                with ZipFile(buffer) as archive:
                    archive.extractall(directory)
                packages[str(directory)] = "briefcast." + name if name in MODULES else name
            check = """
import importlib, json, sys
from pathlib import Path
for root, module in json.loads(sys.argv[1]).items():
    for key in list(sys.modules):
        if key.split(".")[0] == "briefcast":
            del sys.modules[key]
    sys.path.insert(0, root)
    handler = importlib.import_module(module).handler
    if not callable(handler) or not Path(sys.modules[handler.__module__].__file__).is_relative_to(root):
        raise RuntimeError(module)
    sys.path.pop(0)
"""
            subprocess.run(
                [sys.executable, "-I", "-B", "-c", check, json.dumps(packages)], cwd=tmp, check=True
            )
