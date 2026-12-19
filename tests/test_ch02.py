from labs.ch02_model_selection import calculate
from tests import LabTest


class ModelTests(LabTest):
    module = "labs.ch02_model_selection"

    def test_model_gate(self):
        result = calculate(self.paper(2), self.data)
        catalog = result["candidate"]["catalog"]
        carrier = result["candidate"]["carrier"]
        self.assertEqual(catalog["export"], ["swift", "frontier"])
        self.assertEqual(carrier["export"], ["relay", "frontier"])
        self.assertEqual(catalog["models"]["relay"]["reviewed"],
                         19)
        self.assertEqual(catalog["models"]["relay"]["missing"],
                         ["C20"])
        self.assertEqual(carrier["models"]["swift"]["reason"],
                         "critical")
        self.assertEqual(result["swift_only"]["disposition"],
                         "review")
        self.assertEqual(result["baseline"]["catalog"]["export"],
                         ["frontier"])

    def test_false_review_and_latency(self):
        for row in self.data["model_cases.json"]["rows"]:
            if row["id"] == "C20":
                row["labels"]["relay"] = False
        paper = self.paper(2)
        paper["carrier_limit_ms"] = 1600
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["catalog"]["export"],
                         ["swift", "relay", "frontier"])
        self.assertEqual(result["carrier"]["export"], ["relay"])
        self.assertEqual(
            result["catalog"]["models"]["relay"]["accepted"], 19
        )

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(2)
