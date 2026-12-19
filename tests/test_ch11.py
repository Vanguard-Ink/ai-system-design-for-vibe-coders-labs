from copy import deepcopy
import json

from labs.ch11_build_vs_buy import (
    calculate, choose, expand, key, quality, replay, score
)
from tests import LabTest


class OwnershipTests(LabTest):
    module = "labs.ch11_build_vs_buy"

    def test_full_sale_cli(self):
        result = self.invoke("--case", "sale")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        b, c = data["baseline"], data["candidate"]
        self.assertEqual(b["offered"], 50000)
        self.assertEqual(c["offered"], 50000)
        self.assertTrue(data["matched"])
        self.assertEqual((b["p95_ms"], b["misses"], b["jobs"],
                          b["spent_ud"]), (12250, 37000, 9000,
                                           756000000))
        self.assertEqual((c["p95_ms"], c["misses"], c["jobs"],
                          c["spent_ud"]), (2450, 0, 10000,
                                           148500000))
        self.assertEqual(b["decision"], "HOLD")
        self.assertEqual(c["decision"], "PASS")
        self.assertEqual((b["attempts"], b["upstream_429"]),
                         (50000, 8000))
        self.assertEqual((c["attempts"], c["upstream_429"]),
                         (21000, 1000))
        self.assertEqual(c["completed_live"], 39000)
        self.assertEqual(c["critical_ok"], 1000)
        self.assertEqual(c["prefix"], [6000, 6000])
        self.assertEqual(c["hits"], 24000)
        self.assertEqual(c["acks"], 10000)
        self.assertTrue(c["ledger_ok"])
        ownership = data["ownership"]
        self.assertEqual(ownership["initial"]["choice"], "HOLD")
        self.assertEqual(ownership["initial"]["missing"],
                         ["buy:export", "buy:owner"])
        self.assertEqual(ownership["api_ud"], 1782000000)
        sensitivity = ownership["sensitivity"]
        self.assertEqual([r["choice"] for r in sensitivity],
                         ["hybrid", "build", "build"])
        self.assertEqual(
            [r["totals"][0]["total_ud"] for r in sensitivity],
            [19782000000, 21282000000, 22282000000]
        )
        self.assertEqual(sensitivity[1]["totals"][1]["total_ud"],
                         21282000000)
        self.assertEqual(ownership["no_scope"]["choice"], "HOLD")
        a1 = data["candidate_attempts"]["('north', 'q65', 1)"]
        a2 = data["candidate_attempts"]["('north', 'q65', 2)"]
        self.assertEqual((a1["start"], a1["end"], a1["status"]),
                         (0, 100, "429"))
        self.assertEqual(a1["hint_ms"], 400)
        self.assertEqual(a1["earliest_retry_ms"], 500)
        self.assertEqual((a2["start"], a2["end"], a2["status"]),
                         (1000, 2300, "review"))

    def test_roster(self):
        rows = expand(self.data["workload.json"])
        self.assertEqual(len(rows), 50000)
        self.assertEqual([r.rid for r in rows],
                         [f"q{i}" for i in range(62, 50062)])

    def test_dynamic_paper_and_constrained_hold(self):
        paper = self.paper(11)
        data = calculate(paper, self.data)
        self.assertEqual(data["candidate"]["assigned_live"], 40)
        self.assertEqual(data["candidate"]["assigned_jobs"], 10)
        self.assertEqual(data["candidate"]["assigned_critical"],
                         1)
        self.assertEqual(data["candidate"]["decision"], "PASS")
        paper["rows"] = paper["rows"][:10]
        data = calculate(paper, self.data)
        self.assertEqual(data["candidate"]["assigned_live"], 8)
        self.assertEqual(data["candidate"]["assigned_jobs"], 2)
        paper["slots"] = 0
        data = calculate(paper, self.data)
        self.assertEqual(data["candidate"]["decision"], "HOLD")
        self.assertEqual(
            data["ownership"]["sensitivity"][0]["choice"], "HOLD"
        )

    def test_e04_dispositions(self):
        config = {**self.data["workload.json"], **self.paper(11)}
        card = self.data["rate_card.json"]
        models = self.data["model_cases.json"]
        sim = replay(True, config, card, models)
        row = next(r for r in sim.rows if r.rid == "q68")
        end, _ = sim.results[key(row)]
        sim.results[key(row)] = (end, "review")
        result = score(sim)
        self.assertEqual(result["misses"], 1)
        self.assertEqual(result["decision"], "HOLD")
        row = next(r for r in sim.rows if r.kind == "job")
        end, _ = sim.results[key(row)]
        sim.results[key(row)] = (end, "failed")
        self.assertEqual(score(sim)["jobs"], 9)

    def test_e04_full_sale_wrong_review(self):
        config = self.data["workload.json"]
        sim = replay(True, config, self.data["rate_card.json"],
                     self.data["model_cases.json"])
        for row in sim.rows:
            if row.pos == 6:
                end, _ = sim.results[key(row)]
                sim.results[key(row)] = (end, "review")
        result = score(sim)
        self.assertEqual(result["misses"], 1000)
        self.assertEqual(result["decision"], "HOLD")

    def test_e05_invalid_vectors_and_buy(self):
        rows = self.data["option_profiles.json"]["rows"]
        controls = {r["id"]: r["controls"] for r in rows}
        costs = {r["id"]: r["costs"] for r in rows}
        for invalid in ([], [True]*4, [1]*6, "invalid"):
            bad = deepcopy(controls)
            bad["buy"] = invalid
            result = choose(10, bad, costs, True, True, 0)
            self.assertEqual(result["choice"], "HOLD")
            self.assertEqual(result["reason"],
                             "incomplete option evidence")
        for invalid in ([0]*5, [True]*6, [-1]*6, [1.5]*6):
            bad = deepcopy(costs)
            bad["buy"] = invalid
            result = choose(10, controls, bad, True, True, 0)
            self.assertEqual(result["choice"], "HOLD")
        bad = deepcopy(costs)
        del bad["buy"]
        self.assertEqual(
            choose(10, controls, bad, True, True, 0)["choice"],
            "HOLD"
        )
        controls["buy"] = [True]*6
        result = choose(10, controls, costs, True, True,
                        1782000000)
        self.assertEqual(result["choice"], "buy")
        self.assertEqual(result["totals"][0]["total_ud"],
                         12782000000)

    def test_missing_quality(self):
        models = self.data["model_cases.json"]
        self.assertTrue(quality(models)["passed"])
        models["release_labels"]["C20"] = None
        self.assertFalse(quality(models)["passed"])
        data = calculate(self.paper(11), self.data)
        self.assertEqual(data["candidate"]["decision"], "PASS")
        self.assertEqual(
            data["ownership"]["sensitivity"][0]["choice"], "HOLD"
        )

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(11)
        result = self.invoke("--unknown")
        self.assertEqual(result.returncode, 2)

    def test_constrained_cli_hold(self):
        paper = self.paper(11)
        paper["slots"] = 0
        result = self.override(paper)
        self.assertEqual(result["candidate"]["decision"], "HOLD")
        self.assertEqual(
            result["ownership"]["sensitivity"][0]["choice"],
            "HOLD"
        )

    def test_e06_retry_hint(self):
        config = {**self.data["workload.json"], **self.paper(11)}
        config["retry_hint_ms"] = 3500
        config["retry_earliest_offset_ms"] = 3600
        sim = replay(True, config, self.data["rate_card.json"],
                     self.data["model_cases.json"])
        self.assertEqual(sim.results[("north", "q65")],
                         (100, "hold:deadline"))
        self.assertNotIn(("north", "q65", 2), sim.ledger)
