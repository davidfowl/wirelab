"""Keep observed failures visible even when the replay itself passes."""
from collections import Counter
import unittest

from .oracle import thresholds
from .replay import HERE, MS, charge, check_trace, records, replay, verify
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

    def test_after_merge(self):
        # Keep the new parser build separate from the original 122 launches.
        info, *rows = records("merged", HERE)
        self.assertEqual(info["group"], "controls")
        self.assertEqual(info["cpus"], [0, 1])
        self.assertNotEqual(info["hashes"]["plain"], records("controls", HERE)[0]["hashes"]["plain"])
        for r, point in zip(rows, schedule("controls"), strict=True):
            verify(r, point, False)
            self.assertTrue(r["passed"])

    def test_wrong_rank_with_valid_thresholds(self):
        # Reproduce the reviewer's mutation on the first gap waiter.
        r = records("trace", HERE)[2]
        starts = {e[0]: e[1] for e in r["events"]}
        swapped = {4: starts[5], 5: starts[4]}
        for e in r["events"]:
            if e[0] in swapped:
                e[1] = swapped[e[0]]
        limits = thresholds(e[1:4] for e in r["events"])
        for e, (_, gap, _) in zip(r["events"], limits, strict=True):
            e[4] = gap
            e[5] = int(e[2] - e[1] < gap)
        with self.assertRaisesRegex(ValueError, "newer peer selected"):
            check_trace([r])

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
