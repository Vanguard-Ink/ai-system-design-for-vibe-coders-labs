from labs.ch04_rate_limits import calculate
from labs.provider import ready_at
from tests import LabTest


class RateTests(LabTest):
    module = "labs.ch04_rate_limits"

    def test_pacing(self):
        result = calculate(self.paper(4), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual((base["calls"], base["upstream_429"],
                          base["spent_ud"]), (5, 4, 4000))
        self.assertEqual((new["calls"], new["upstream_429"],
                          new["waits"], new["spent_ud"]),
                         (5, 3, 2, 22000))
        self.assertIn([2100, "q1", "answer"], new["decisions"])

    def test_e01_zero_request_limit(self):
        paper = self.paper(4)
        paper["windows"]["sale"][1] = 0
        new = calculate(paper, self.data)["candidate"]
        self.assertEqual(new["calls"], 0)
        self.assertEqual(new["spent_ud"], 0)
        self.assertEqual(list(new["dispositions"].values()),
                         ["review:capacity"]*3)

    def test_e02_hint_deadline(self):
        paper = self.paper(4)
        for row in paper["script"]:
            if row[0] in ("q1", "q2") and row[1] == 1:
                row[-1] = 3500
        new = calculate(paper, self.data)["candidate"]
        self.assertIn([100, "q1", "review:deadline"],
                      new["decisions"])
        self.assertIn([100, "q2", "review:deadline"],
                      new["decisions"])
        paper["script"][0][-1] = 1600
        new = calculate(paper, self.data)["candidate"]
        self.assertIn("q1:2", new["attempts"])

    def test_rolling_boundary(self):
        windows = {"sale": (1000, 1, 3)}
        history = {"sale": [(0, 3)]}
        self.assertEqual(ready_at(history, ("sale",), 999, 3,
                                  windows), 1000)
        self.assertEqual(ready_at(history, ("sale",), 1000, 3,
                                  windows), 1000)

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(4)

    def test_dangling_attempt(self):
        paper = self.paper(4)
        paper["script"][0][0] = "missing"
        self.check_invalid(paper)
