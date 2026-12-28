from copy import deepcopy
import json
import unittest

from . import indexed, report


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (report.HERE / "weak.jsonl").open() as stream:
            cls.pins = json.loads(next(stream))
            cls.rows = list(map(json.loads, stream))
        cls.timed = report.read(report.HERE / "timing.jsonl")

    def test_counts(self):
        report.check(self.pins, self.rows, self.timed)
        self.assertEqual(80000, sum(r["load"]["checked"] for r in self.rows if r["load"]))
        self.assertEqual(1512000, sum(r["load"]["checked"] for r in self.timed))

    def test_bad_inputs(self):
        for name, change in (
            ("missing control", lambda p, r, t: r.pop()),
            ("switched arm", lambda p, r, t: t[0].update(build=p["clear/Store"])),
            ("early sample", lambda p, r, t: t[0].update(quiet_ns=249999999)),
            ("still open", lambda p, r, t: t[0]["drained"].update(established=1)),
            ("lost live peer", lambda p, r, t: r[0]["load"]["active"].update(alive=3)),
            ("missed seed", lambda p, r, t: r[0]["empty"].update(total=4)),
            ("missing GC", lambda p, r, t: r[0]["stopped"].update(gc=r[0]["empty"]["gc"])),
            ("missing GET", lambda p, r, t: r[0]["load"].update(checked=1999)),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                inputs = deepcopy((self.pins, self.rows, self.timed))
                change(*inputs)
                report.check(*inputs)

    def test_same_count_different_peers(self):
        # Peers 0 and 2 used the same slot. Only peer 2 was last.
        predicted = indexed.latest([2, 0, 2, 1])
        self.assertEqual([1, 3, 2], predicted)
        for mask, discrepancies in (("0111", (0, 0)), ("1101", (1, 1))):
            self.assertEqual(indexed.compare({"empty": {"mask": mask}}, predicted), discrepancies)
