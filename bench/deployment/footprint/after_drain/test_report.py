from copy import deepcopy
import unittest

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.read(report.HERE)

    def test_direct_positive_control(self):
        for row in self.rows:
            hits = row["empty"]["previous"]["holding"]
            expected = 1 + row["peers"] * row["groups"] if row["arm"] == "stock" and row["peers"] else 0
            self.assertEqual(hits, expected)
        self.assertEqual("\n".join(report.trace(self.pins, self.rows)) + "\n", report.TRACE.read_text())

    def test_observation_is_not_the_expectation(self):
        # The clear arm can have a disposed Socket elsewhere in the heap.
        # Move it into a waiting frame. The target must stay unchanged.
        row = next(r for r in self.rows if r["arm"] == "clear" and r["empty"]["previous"]["disposed"])
        row["empty"]["previous"].update(holding=1, previous=1, bytes=112)
        report.validate(self.pins, self.rows)
        trace = list(report.trace(self.pins, [row]))
        self.assertIn("  expect holds", trace)
        self.assertIn("  previous(1) 1", trace)

    def test_reject_inconsistent_capture(self):
        for label, change in (
            ("missing process", lambda rows: rows.pop()),
            ("listener after stop", lambda rows: rows[0]["stopped"]["after"].update(listening=1)),
            ("missing accept", lambda rows: rows[0]["empty"]["accepts"]["operations"].update(pending=7)),
            ("only cached objects", lambda rows: rows[0]["empty"]["accepts"]["eventArgs"].update(pending=0)),
            ("live peer", lambda rows: rows[0]["empty"]["previous"].update(peers=1)),
            ("duplicated peer", lambda rows: rows[0]["empty"]["previous"].update(previous=4, bytes=448)),
            ("wrong heap sum", lambda rows: rows[0]["empty"]["census"]["other"].update(bytes=1)),
            ("partial workload", lambda rows: rows[0]["load"].update(checked=1999)),
            ("wrong collector", lambda rows: rows[0]["ready"].update(serverGC=False)),
        ):
            with self.subTest(case=label), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                change(rows)
                report.validate(self.pins, rows)
