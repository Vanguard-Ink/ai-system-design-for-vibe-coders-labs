from labs.ch06_queues import calculate
from tests import LabTest


class QueueTests(LabTest):
    module = "labs.ch06_queues"

    def test_batches_and_partial_failure(self):
        result = calculate(self.paper(6), self.data)
        base, new = result["baseline"], result["candidate"]
        self.assertEqual((base["complete"], base["pending"],
                          base["spent_ud"]), (2, 1, 11000))
        self.assertEqual((new["complete"], new["acked"],
                          new["on_time"], new["spent_ud"]),
                         (3, 4, 3, 14000))
        self.assertEqual(new["offered_jobs"], 5)
        self.assertEqual(new["states"]["j2"], "failed:validation")
        self.assertEqual(new["states"]["j4"], "overflow")
        self.assertEqual(new["dup"], 2)
        self.assertEqual(new["attempts"][-1]["members"], ["j5"])

    def test_e03_late_completion(self):
        paper = self.paper(6)
        for age, late in ((29500, 0), (29501, 1), (30000, 1)):
            paper["max_age"] = age
            new = calculate(paper, self.data)["candidate"]
            self.assertEqual(new["complete"], 3)
            self.assertEqual(new["late"], late)
            self.assertEqual(new["on_time"], 3-late)

    def test_conflicting_submission(self):
        paper = self.paper(6)
        paper["rows"][-1][3] = "changed-source"
        self.check_invalid(paper)

    def test_cli(self):
        self.check_cli()
        self.check_invalid()
        self.check_duplicate(6)
