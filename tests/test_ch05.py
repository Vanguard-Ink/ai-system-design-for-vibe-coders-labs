from labs.ch05_caching import calculate
from tests import LabTest


class CacheTests(LabTest):
    module = "labs.ch05_caching"

    def test_price_and_scope(self):
        result = calculate(self.paper(5), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual((base["calls"], base["spent_ud"]),
                         (5, 25000))
        self.assertEqual((new["calls"], new["spent_ud"]),
                         (4, 13250))
        self.assertEqual(new["response"], [1, 5])
        self.assertEqual(new["wrong"], [0, 1])
        self.assertEqual(new["prefix"], [3, 4])
        self.assertEqual(result["ud_saved"], 11750)
        self.assertEqual(new["prefix_ud_saved"], 6750)
        self.assertEqual([r["reason"] for r in new["decisions"]],
                         ["response_hit", "below_threshold",
                          "expired", "scope:context",
                          "scope:prompt"])

    def test_threshold_boundary(self):
        paper = self.paper(5)
        paper["threshold"] = 0.89
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["response"], [2, 5])
        self.assertEqual(result["wrong"], [1, 2])
        self.assertEqual(result["prefix"], [2, 3])

    def test_cli(self):
        self.check_cli()
        output = self.invoke().stdout
        self.assertNotIn("20% through noon", output)
        self.assertNotIn("One unit per order", output)
        self.check_invalid()
        self.check_duplicate(5)

    def test_valid_override(self):
        paper = self.paper(5)
        paper["threshold"] = 0.89
        result = self.override(paper)
        self.assertEqual(result["candidate"]["wrong"], [1, 2])
