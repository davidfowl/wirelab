"""Exercise native differences, boundary and comparison coverage."""
from copy import deepcopy
import subprocess
from unittest import TestCase

from . import controls, replay
from .capture import HERE, pins


class Rule(TestCase):
    def test_early_reservation(self):
        proof = (HERE / "Initial.lean").read_text()
        changed = proof.replace("16384 ≤ used", "16383 ≤ used")
        self.assertNotEqual(changed, proof)
        p = subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], text=True,
                           input=changed, capture_output=True, timeout=90)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("counterexample", p.stdout)

    def test_all_pairs(self):
        pairs = replay.triples({"example": (1, 2, 3)})
        self.assertEqual(list(pairs.values()), [(1, 2), (1, 3), (2, 3)])
        with self.assertRaisesRegex(ValueError, "arm count"):
            replay.triples({"example": (1, 2)})


class Boundary(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hashes = pins()
        cls.case = ("fixed", 16384, 262145)
        cls.traces = dict(zip(controls.prior.CASES,
                              controls.prior.records(HERE / "controls/initial-trace.jsonl"), strict=True))

    def setUp(self):
        self.row = deepcopy(self.traces[self.case])

    def check(self):
        return controls.trace(self.row, self.hashes["initial"], self.case)

    def test_two_sizes(self):
        self.assertEqual(self.check()[1], (262145, 524288))
        case = ("fixed", 16384, 262144)
        self.assertEqual(controls.trace(self.traces[case], self.hashes["initial"], case)[1],
                         (262144, 262144))

    def test_old_rule_rejects_new_trace(self):
        sample = dict(self.row, arm="stage")
        with self.assertRaisesRegex(ValueError, "unexpected remap"):
            controls.prior.trace(sample, "stage", self.hashes["initial"], self.case)

    def test_staged_trace_does_not_show_doubling(self):
        folder = controls.prior.HERE / "controls"
        earlier = dict(zip(controls.prior.CASES,
                           controls.prior.records(folder / "stage-trace.jsonl"), strict=True))
        self.row = dict(earlier[self.case], arm="initial", sha256=self.hashes["initial"])
        with self.assertRaisesRegex(ValueError, "expected final doubling"):
            self.check()

    def test_dropped_growth(self):
        self.row["maps"] = [r for r in self.row["maps"] if r[1] != "mremap"]
        with self.assertRaisesRegex(ValueError, "expected final doubling"):
            self.check()

    def test_wrong_marker(self):
        self.row["again"] += 1
        with self.assertRaisesRegex(ValueError, "second pause"):
            self.check()

    def test_wrong_sum(self):
        self.row["result"] = "262145 0"
        with self.assertRaisesRegex(ValueError, "body"):
            self.check()

    def test_wrong_binary(self):
        self.row["sha256"] = self.hashes["stage"]
        with self.assertRaisesRegex(ValueError, "upload identity"):
            self.check()

    def test_remap_too_early(self):
        remap, = [r for r in self.row["maps"] if r[1] == "mremap"]
        remap[0] = next(at for at, op, size, _ in self.row["maps"] if op == "mmap" and size == 524288)
        with self.assertRaisesRegex(ValueError, "remap position"):
            self.check()

    def test_unrelated_map_can_pass(self):
        baseline = self.check()
        event = next(r for r in self.row["maps"] if r[1] == "mmap" and r[2] == 2104)
        event[2] += 1
        self.assertEqual(self.check(), baseline)

    def test_only_fixed_crossings_lose_the_old_guarantee(self):
        cases = [case for case, row in self.traces.items()
                 if case[0] == "fixed" and case[2] >= 262144
                 and controls.rejected(row, self.hashes["initial"], case)]
        self.assertEqual(cases, [("fixed", n, 300000) for n in (16383, 16384, 32768)]
                         + [("fixed", 16384, 262145)])
