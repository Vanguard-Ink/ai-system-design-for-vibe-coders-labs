from labs.ch03_routing import calculate
from tests import LabTest


class RoutingTests(LabTest):
    module = "labs.ch03_routing"

    def test_bounded_attempts(self):
        result = calculate(self.paper(3), self.data)
        old = {r["rid"]: r for r in result["baseline"]}
        new = {r["rid"]: r for r in result["candidate"]}
        self.assertEqual(old["q2"]["ms"], 3050)
        self.assertEqual(old["q2"]["terminal"], "late")
        self.assertEqual(new["q2"]["ms"], 1950)
        self.assertEqual(new["q2"]["calls"], 1)
        self.assertEqual(new["q2"]["spent_ud"], 12000)
        self.assertEqual(new["q1"]["ms"], 2700)
        self.assertEqual(new["q1"]["spent_ud"], 30000)
        self.assertEqual(new["q3"]["reason"], "capacity")
        self.assertEqual(new["q4"]["reason"], "spend")
        self.assertEqual(new["q6"]["calls"], 2)
        self.assertEqual(new["q6"]["spent_ud"], 27000)
        self.assertEqual(new["q7"]["calls"], 0)
        self.assertEqual(new["q9"]["calls"], 0)

    def test_deadline_boundary(self):
        paper = self.paper(3)
        paper["rows"][0][2] = 300
        result = calculate(paper, self.data)["candidate"][0]
        self.assertEqual(result["calls"], 2)
        paper["rows"][0][2] = 301
        result = calculate(paper, self.data)["candidate"][0]
        self.assertEqual(result["reason"], "deadline")
        self.assertEqual(result["calls"], 1)

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(3)
