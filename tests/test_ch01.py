from pathlib import Path
import shutil
from tempfile import mkdtemp

from labs.ch01_budget import Ledger, calculate
from labs.replay import ROOT
from tests import LabTest


class BudgetTests(LabTest):
    module = "labs.ch01_budget"

    def test_paper_arithmetic(self):
        result = calculate(self.paper(1), self.data)
        base = result["baseline"]
        self.assertEqual(base["p95_ms"], 3450)
        self.assertEqual(base["deadline_misses"], 2)
        self.assertEqual(base["known_ud"], 46000)
        self.assertEqual(base["cap_ud"], 45000)
        self.assertEqual(base["decision"], "HOLD")
        next_run = result["candidate"]
        self.assertEqual(next_run["p95_ms"], 3000)
        self.assertEqual(next_run["deadline_misses"], 1)
        self.assertEqual(next_run["known_ud"], 46000)
        self.assertEqual(next_run["decision"], "HOLD")
        self.assertEqual(result["missing_usage"]["known_ud"],
                         32000)
        self.assertEqual(result["missing_usage"]["missing"],
                         ["a3"])
        self.assertEqual(result["settled"]["decisions"]["a3"],
                         "cap")
        self.assertEqual(result["unresolved"]["held_ud"], 18000)

    def test_reserved_boundary(self):
        ledger = Ledger(45000)
        self.assertEqual(ledger.reserve("a1", 18000), "reserved")
        self.assertEqual(ledger.reserve("a2", 22000), "reserved")
        ledger.settle("a1", None)
        ledger.settle("a2", 20000)
        self.assertEqual(ledger.reserve("a3", 13000),
                         "usage_hold")
        ledger.settle("a1", 12000)
        self.assertEqual(ledger.reserve("a3", 13001), "cap")
        self.assertEqual(ledger.reserve("a3", 13000), "reserved")
        self.assertEqual(ledger.reserve("a3", 0), "duplicate")
        with self.assertRaises(ValueError):
            ledger.settle("a3", 13001)
        self.assertEqual(ledger.reserved_ud, 13000)

    def test_cli(self):
        result = self.check_cli()
        self.assertEqual(result["baseline"]["known_ud"], 46000)
        self.check_invalid()
        self.check_duplicate(1)

    def test_dangling_attempt(self):
        paper = self.paper(1)
        paper["attempts"][0][1] = "unknown"
        self.check_invalid(paper)

    def test_manifest_checksum(self):
        path = Path(mkdtemp(dir=ROOT.parent)).resolve()
        self.assertEqual(path.parent, ROOT.parent.resolve())
        try:
            shutil.copytree(ROOT, path / "fixtures")
            paper = path / "fixtures/paper_cases/ch01.json"
            with paper.open("a", encoding="utf-8") as stream:
                stream.write(" ")
            result = self.invoke("--fixture",
                                 str(path/"fixtures"))
            self.assertEqual(result.returncode, 2)
            self.assertIn("checksum", result.stderr)
        finally:
            shutil.rmtree(path)
