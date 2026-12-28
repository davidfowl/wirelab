from itertools import pairwise, permutations
import unittest

from . import report
from .run import ARMS, LANES, schedule


class Schedule(unittest.TestCase):
    def test_balanced(self):
        for lanes in LANES:
            blocks = [[a for i, count, a in schedule(False) if (i, count) == (n, lanes)]
                      for n in report.ROUNDS]
            for row in blocks:
                self.assertCountEqual(row, ARMS)
            for col in zip(*blocks, strict=True):
                self.assertCountEqual(col, ARMS)
            self.assertCountEqual([p for row in blocks for p in pairwise(row)], permutations(ARMS, 2))


class Captures(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.base.read(report.HERE / "trials.jsonl")

    def test_complete(self):
        self.assertEqual(len(report.validate(self.pins, self.rows, False)), 72)
        self.assertEqual(len(report.validate(*report.base.read(report.HERE / "probe.jsonl"), True)), 16)

    def test_omit_slowest(self):
        self.rows.remove(max(self.rows, key=lambda r: r["scheduled_us"][1]))
        with self.assertRaises(ValueError):
            report.validate(self.pins, self.rows, False)

    def test_wrong_arm(self):
        writer = next(r for r in self.rows if r["server"] == "writer")
        writer["binary"] = self.pins["both/Store"]
        with self.assertRaisesRegex(ValueError, "host"):
            report.validate(self.pins, self.rows, False)

    def test_relabelled_control(self):
        self.rows[4] = dict(self.rows[0], server="repeat")
        with self.assertRaisesRegex(ValueError, "duplicate wave"):
            report.validate(self.pins, self.rows, False)

    def test_wrong_payload(self):
        self.rows[-1]["body_bytes"] = 3
        with self.assertRaisesRegex(ValueError, "different response"):
            report.validate(self.pins, self.rows, False)

    def test_same_driver_and_controls(self):
        prior, _ = report.base.read(report.HERE.parent / "growth/trials.jsonl")
        report.paired(self.pins, prior)
        for key in prior:
            with self.assertRaisesRegex(ValueError, "growth artifacts"):
                report.paired(self.pins, {**prior, key: "0"*64})
