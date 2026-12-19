from copy import deepcopy

from labs.ch07_gateway import Gateway, calculate
from tests import LabTest


class GatewayTests(LabTest):
    module = "labs.ch07_gateway"

    def test_contract_and_spend(self):
        result = calculate(self.paper(7), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual(base["invalid_released"], ["q26", "q27"])
        self.assertEqual(new["invalid_released"], [])
        self.assertEqual((new["released"], new["calls"],
                          new["spent_ud"]), (4, 5, 40000))
        self.assertEqual(new["holds"], {"q26": "contract",
                                        "q27": "contract",
                                        "q32": "spend"})
        self.assertEqual(new["hold_origins"],
                         {"q26": "cache", "q27": "batch"})
        self.assertEqual(new["dispositions"]["q25"],
                         "blocked:input")

    def test_policy_snapshot_after_ack(self):
        paper = deepcopy(self.paper(7))
        card = self.data["rate_card.json"]
        gateway = Gateway(paper, card)
        snap = gateway.admit_request(
            5200, "q31", "north", "enrich", "sku-7:a", "Enrich"
        )
        paper["policy"]["labels"]["enrich"] = "wrong"
        paper["policy"]["cap"] = 0
        paper["policy"]["routes"]["enrich"].clear()
        with self.assertRaises(TypeError):
            snap["policy"]["labels"]["enrich"] = "wrong"
        end = gateway.dispatch(5800, "q31", snap)
        self.assertEqual(end, 6300)
        self.assertEqual(gateway.released["q31"], "enriched")
        self.assertEqual(gateway.spent, 3000)

    def test_cap_boundary(self):
        paper = self.paper(7)
        paper["policy"]["cap"] = 43000
        paper["script"].append(["q32", "batch", "ok", 500, 3,
                                {"answer": "item",
                                 "status": "enriched",
                                 "source": "sku-8:a"}])
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["released"], 5)
        self.assertEqual(result["spent_ud"], 43000)
        self.assertNotIn("q32", result["holds"])

    def test_cli(self):
        self.check_cli()
        output = self.invoke().stdout
        self.assertNotIn("Support will review", output)
        self.assertNotIn("20% through noon", output)
        self.check_invalid()
        self.check_duplicate(7)
