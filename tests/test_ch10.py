from labs.ch10_tenants import calculate, run
from tests import LabTest


class TenantTests(LabTest):
    module = "labs.ch10_tenants"

    def test_shared_quota(self):
        result = calculate(self.paper(10), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual((base["done"], base["upstream_429"]),
                         (2, 2))
        self.assertEqual((new["done"], new["upstream_429"]),
                         (4, 0))
        self.assertEqual(base["misses"], [4, 2])
        self.assertEqual(new["misses"], [4, 0])
        self.assertEqual(new["spent_ud"], 16000)
        self.assertEqual(result["four_workers"]["done"], 4)
        self.assertEqual(result["cache_probes"],
                         {"q60": "hit", "q61": "miss"})
        ids = [r["aid"] for r in new["attempts"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_one_worker_shared(self):
        result = run(self.paper(10), self.data["rate_card.json"],
                     1, True)
        actual = [(r["start"], r["rid"])
                  for r in result["attempts"]]
        self.assertEqual(actual, [(0, "q52"), (500, "q58"),
                                  (1000, "q53"), (1500, "q59")])
        self.assertEqual(result["done"], 4)

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(10)
