"""Keep observed failures visible even when the replay itself passes."""
from collections import Counter
import unittest

from .replay import MS, charge, replay, verify
from .run import schedule


class GapTests(unittest.TestCase):
    def test_evidence(self):
        rows, samples, charges = replay()
        self.assertEqual((len(rows), samples, len(charges)), (122, 1532, 6))
        misses = [r for r in rows if not r["passed"]]
        self.assertEqual(Counter((r["policy"], r["delay_ms"]) for r in misses),
                         {("current", 350): 6, ("current", 400): 6,
                          ("current", 550): 2, ("gap", 550): 2})
        for r in misses:
            self.assertEqual(r["error"], "oldest peer lost reuse")
            self.assertLess(r["received_ns"], r["target_ns"])
        for r in rows:
            if r["case"] == "reuse":
                self.assertTrue(r["waiter_ok"])
        # Ages come from the worker clock. The sleep alone cannot
        # establish which side of the cap the selected peer reached.
        waiters = [r for r in rows if r["case"] == "waiter" and "events" in r and r["policy"] == "gap"]
        for r in waiters:
            [final] = [e for e in r["events"] if e[-1] == 3]
            self.assertEqual(final[4] == 700 * MS, r["delay_ms"] == 350)
        self.assertEqual(sum(r["start_ns"] < next(e[3] for e in r["events"] if e[-1] == 3)
                             for r in waiters), 2)
        point = next(schedule("trace"))
        for change in (dict(delay_ms=10), dict(policy="gap"), dict(duration_ms=0)):
            with self.assertRaises(ValueError):
                verify(dict(rows[0], **change), point, True)

    def test_late_handover_uses_slack(self):
        start = 1000 * MS
        moved = start + 100 * MS
        first = [0, start, moved + 500 * MS, moved, 500 * MS, 0, 1]
        second = [0, start, moved + 550 * MS, moved, 500 * MS, 0, 3]
        row = dict(start_ns=start, events=[first, second], received_ns=start + 1000 * MS - 1)
        self.assertEqual(charge(row), 450 * MS - 1)
        row["received_ns"] += 1
        with self.assertRaisesRegex(ValueError, "budget exhausted"):
            charge(row)
        second[3] += 1
        with self.assertRaisesRegex(ValueError, "different idle"):
            charge(row)
