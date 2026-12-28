import unittest

from . import report
from .run import GETS, PEERS, waves


class Turnover(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.base.read(report.HERE / "trials.jsonl")
        self.prior = report.HERE.parent / "growth"
        self.last = self.rows[4]["cycles"][-1]

    def rejected(self):
        with self.assertRaises(ValueError):
            report.check(self.pins, self.rows, self.prior)

    def test_equal_totals(self):
        report.check(self.pins, self.rows, self.prior)
        self.assertEqual(len(self.rows), 12)
        for row in self.rows:
            groups = row["cycles"]
            self.assertEqual(PEERS * GETS, sum(c["checked"] + 2 * PEERS for c in groups))
        self.assertEqual([waves(i) for i in (1, 2, 7)], [96, 47, 12])
        with self.assertRaises(ValueError):
            waves(3)

    def test_missing_reverse_order(self):
        self.rows.pop()
        self.rejected()

    def test_wrong_host(self):
        self.rows[0]["binary"] = self.rows[1]["binary"]
        self.rejected()

    def test_wrong_groups(self):
        self.rows[4]["groups"] = 2
        self.rejected()

    def test_wrong_paced_total(self):
        self.last["checked"] -= 1
        self.rejected()

    def test_wrong_final_sweep(self):
        self.last["final_checked"] -= 1
        self.rejected()

    def test_wrong_seed(self):
        self.last["body_bytes"] = 3
        self.rejected()

    def test_no_drain(self):
        self.last["empty"]["peers"] = 1
        self.rejected()

    def test_wrong_cpu_interval(self):
        self.last["group_cpu_ns"] = self.last["cpu_ns"] - 1
        self.rejected()

    def test_missed_collection(self):
        group = self.rows[1]["cycles"][-1]
        group["empty_collected"]["gc"]["collections"] = group["empty"]["gc"]["collections"]
        self.rejected()

    def test_duplicate_wave_trace(self):
        self.rows[-1]["cycles"] = self.rows[0]["cycles"]
        self.rejected()
