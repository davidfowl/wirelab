"""Preserve both the early-worker failure and the distinct group-cutoff failure."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from .replay import HERE, MS, key, one, replay, rows, trial, verify


def sample(name="fence_delay", delay=0, mode="events"):
    return next(r for r in rows(HERE/(mode+".jsonl")) if (r["arm"], r["delay"]) == (name, delay))


class Events(TestCase):
    def test_both_orders(self):
        for mode in ("events", "backwards"):
            for phase in (0, 15):
                old = verify(sample("fifo_delay", phase, mode))
                new = verify(sample("fence_delay", phase, mode))
                self.assertLess(old[1], 0)
                self.assertGreater(new[1], 0)
                self.assertIn(1, old[-1])
                self.assertGreaterEqual(old[0][-1][1], 1000*MS)
                if phase or mode == "backwards":
                    self.assertLess(new[0][-1][-1], 1000*MS)

    def test_cutoff_overlaps_previous_drain(self):
        row = sample()
        times, gap, escaped, retired = verify(row)
        self.assertGreater(gap, 0)
        self.assertEqual(escaped, [(7, 2405657)])
        self.assertEqual(retired, [1])
        self.assertGreater(times[-1][1], 1000*MS)
        events = row["events"]
        last = [e for e in events if e[0] == "P"][-2:]
        previous = one([e for e in events if e[0] == "D" and key(e) == key(last[0])])
        successor = one([e for e in events if e[0] == "V" and key(e) == key(last[1]) and e[3] == 2])
        self.assertLess(successor[-1], previous[3])
        last[1][-1] = last[1][-2] - 1
        with self.assertRaisesRegex(ValueError, "ungated"):
            verify(row)

    def test_late_grant_does_not_establish_worker_progress(self):
        row = sample()
        g = [e for e in row["events"] if e[0] == "G"][1]
        self.assertEqual(g[-2:], [0, 1])  # A vacancy bypasses the hold.
        g[-2] = 1
        with self.assertRaisesRegex(ValueError, "early grant"):
            verify(row)

    def test_short_pause(self):
        row = sample()
        stall = one([e for e in row["events"] if e[0] == "S"])
        stall[4] = stall[3] + 35*MS - 1
        with self.assertRaisesRegex(ValueError, "worker delay"):
            verify(row)

    def test_wrong_admission_generation(self):
        row = sample()
        retirement = one([e for e in row["events"] if e[0] == "R"])
        retirement[2] += 1
        with self.assertRaisesRegex(ValueError, "generation"):
            verify(row)

    def test_changed_listener(self):
        row = sample()
        row["sha256"] = sample("fifo_delay")["sha256"]
        with self.assertRaisesRegex(ValueError, "listener"):
            trial(row, "fence_delay", 0)

    def test_both_pilots_and_all_repeats(self):
        with redirect_stdout(StringIO()):
            failed = replay()
        self.assertEqual(len(failed), 18)
        self.assertIn(("fifo_delay-pilot", "fifo_delay", 0), failed)
        self.assertIn(("events", "fence_delay", 0), failed)
        self.assertIn(("events", "fence", 15), failed)
        self.assertIn(("backwards", "fifo_trace", 0), failed)
        self.assertIn(("fence", "first", "rearm", 15, True), failed)
        self.assertFalse(any(t[0] == "backwards" and t[1].startswith("fence") for t in failed))
