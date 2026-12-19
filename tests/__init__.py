"""Shared test setup and real CLI regression checks."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
import unittest

from labs.replay import ROOT, load


class LabTest(unittest.TestCase):
    def setUp(self):
        self.data = load()

    def paper(self, n):
        return self.data[f"paper_cases/ch{n:02}.json"]

    def invoke(self, *args):
        cmd = [sys.executable, "-m", self.module, "--json"]
        return subprocess.run(cmd + list(args), cwd=ROOT.parent,
                              capture_output=True, text=True)

    def check_cli(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["case"], "paper")
        self.assertIn("baseline", payload)
        self.assertIn("candidate", payload)
        self.assertIn("fixture_revisions", payload)
        return payload

    def check_invalid(self, value=None):
        with NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json",
                dir=ROOT.parent, delete=False) as stream:
            path = Path(stream.name)
            if value is None:
                stream.write("{broken")
            else:
                json.dump(value, stream)
        try:
            result = self.invoke("--fixture", str(path))
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertIn("invalid fixture", result.stderr)
        finally:
            path.unlink()

    def check_duplicate(self, n):
        paper = self.paper(n)
        paper["rows"].append(paper["rows"][0])
        self.check_invalid(paper)

    def override(self, value):
        with NamedTemporaryFile(
                mode="w", encoding="utf-8", suffix=".json",
                dir=ROOT.parent, delete=False) as stream:
            path = Path(stream.name)
            json.dump(value, stream)
        try:
            result = self.invoke("--fixture", str(path))
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        finally:
            path.unlink()
