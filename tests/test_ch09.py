from labs.ch09_prompt_release import bucket_for, calculate
from tests import LabTest


class PromptTests(LabTest):
    module = "labs.ch09_prompt_release"

    def test_rollback(self):
        result = calculate(self.paper(9), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual(base["served"]["q50"]["prompt"], "p2")
        self.assertEqual(new["served"]["q50"]["prompt"], "p1")
        self.assertEqual(new["served"]["q48"]["prompt"], "p2")
        self.assertEqual(new["served"]["q48"]["end"], 1700)
        self.assertEqual(new["feedback"]["e4"]["prompt"], "p2")
        self.assertEqual(len(new["feedback"]), 5)
        self.assertEqual(new["spent_ud"], 60000)
        self.assertEqual(
            [(a["ms"], a["choice"]) for a in new["actions"]],
            [(1450, "hold"), (1500, "rollback")]
        )
        self.assertEqual(new["p2_carrier"],
                         dict(reviewed=2, served=3, events=3,
                              pending=1, critical=2))
        self.assertEqual(bucket_for("north", "c"), 16)

    def test_expiry_and_duplicate(self):
        paper = self.paper(9)
        paper["expiry"]["p1"] = 1550
        paper["rows"].append([2000, "feedback",
                              ["e4", "q48", "down"]])
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["spent_ud"], 64000)
        self.assertEqual(result["served"]["q51"]["end"], 2400)
        self.assertEqual(len(result["feedback"]), 5)

    def test_delayed_review(self):
        paper = self.paper(9)
        for event in paper["rows"]:
            if event[1] == "review" and event[2][0] == "e1":
                event[0] = 1501
        result = calculate(paper, self.data)["candidate"]
        self.assertEqual(result["actions"][1]["choice"], "hold")
        self.assertEqual(result["served"]["q50"]["prompt"], "p2")

    def test_cli(self):
        self.check_cli()
        output = self.invoke().stdout
        self.assertNotIn("Drop the parcel", output)
        self.check_invalid()
        self.check_duplicate(9)

    def test_conflicting_feedback(self):
        paper = self.paper(9)
        paper["rows"].append([2100, "feedback",
                              ["e4", "q48", "up"]])
        self.check_invalid(paper)
