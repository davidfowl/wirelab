"""Challenge the recorded counter and wire boundaries without live traffic."""
import unittest

from .control import check
from .report import load, replay
from .run import delta


class Ledger(unittest.TestCase):
    def setUp(self):
        self.data = load()

    def test_decisions(self):
        args, decisions, table = replay(self.data)
        self.assertEqual((len(args), decisions.count("false"), len(table)), (22, 2, 10))

    def test_counter_omission(self):
        self.data["two"][0]["end"]["returned"] -= 1
        with self.assertRaisesRegex(ValueError, "turnover"):
            replay(self.data)

    def test_no_false_negative_control(self):
        self.data["controls"][1]["counters"] = self.data["controls"][0]["counters"]
        with self.assertRaisesRegex(ValueError, "unmodified"):
            replay(self.data)

    def test_double_execution(self):
        self.data["trials"][1]["end"]["pool"] += 1
        with self.assertRaisesRegex(ValueError, "dispatch"):
            replay(self.data)

    def test_short_callback_hold(self):
        self.data["two-controls"][0]["dispatch"]["observed_ms"] = 1999
        with self.assertRaisesRegex(ValueError, "short callback"):
            replay(self.data)

    def test_wrong_probe(self):
        for row in self.data["trials"]:
            row["ids"]["Http11.dll"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "probe"):
            replay(self.data)

    def test_crossing_window(self):
        first = self.data["within"][0]
        first["end"] = dict(first["start"])
        with self.assertRaisesRegex(ValueError, "batch"):
            replay(self.data)

    def test_impossible_switch(self):
        final = self.data["within"][0]["end"]
        final["pair"] = final["within"] + 1
        with self.assertRaisesRegex(ValueError, "switch"):
            replay(self.data)

    def test_clock_and_order(self):
        final = self.data["plain"][-1]
        final["client"]["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "client"):
            replay(self.data)
        final["client"]["cpu_ns"] -= 1
        final["arm"] = "two"
        with self.assertRaisesRegex(ValueError, "order"):
            replay(self.data)

    def test_balanced_mislabel_is_invisible(self):
        # Counts cannot establish that every queue reason was recorded correctly.
        row = delta(self.data["trials"][1])
        self.assertGreater(row["cost"], 0)
        check(dict(row, cost=row["cost"] - 1, budget=row["budget"] + 1), 0)
