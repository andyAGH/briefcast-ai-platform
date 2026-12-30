import subprocess
import sys
import unittest
from pathlib import Path

import briefcast


class StartupTests(unittest.TestCase):
    def test_imports_local_package(self):
        root = Path(__file__).resolve().parents[1]
        self.assertEqual(Path(briefcast.__file__).resolve(), root / "src/briefcast/__init__.py")

    def test_version(self):
        result = subprocess.run(
            [sys.executable, "-m", "briefcast", "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), f"briefcast {briefcast.__version__}")
