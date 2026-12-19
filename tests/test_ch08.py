from labs.ch08_observability import calculate
from tests import LabTest


class ObservabilityTests(LabTest):
    module = "labs.ch08_observability"

    def test_matching_populations(self):
        result = calculate(self.paper(8), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual(base["p95_ms"], 3100)
        self.assertEqual(new["p95_ms"], 1200)
        self.assertEqual((base["misses"], new["misses"]), (3, 2))
        self.assertEqual((base["done"], base["assigned"]), (6, 8))
        self.assertEqual(base["complete_traces"], 7)
        self.assertEqual(result["before"]["p95_ms"], 1200)
        self.assertEqual(result["q42_path_ms"],
                         dict(wait=2200, provider=700,
                              delivery=200, total=3100))
        by_id = {t["labels"]["rid"]: t for t in base["traces"]}
        self.assertEqual(by_id["q43"]["issue"],
                         "missing-parent:queue")
        self.assertEqual(base["routes"]["relay"]["p95_ms"], 3100)

    def test_wait_and_repair_independent(self):
        paper = self.paper(8)
        paper["wait_cap"] = 800
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["p95_ms"], 1700)
        self.assertEqual(result["misses"], 2)
        paper["missing_queue"] = []
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["p95_ms"], 1700)
        self.assertEqual(result["complete_traces"], 8)

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(8)
