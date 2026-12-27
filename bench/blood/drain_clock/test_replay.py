from contextlib import redirect_stdout
from io import StringIO
import unittest

from . import gap, replay, replacement
from .replay import HERE, MS, rows


class DrainClock(unittest.TestCase):
    def test_original_verdicts(self):
        with redirect_stdout(StringIO()):
            failures = replay.review()
        self.assertEqual(len(failures), 16)
        for name, arm, _, close in failures:
            self.assertIn(name, ("first", "reverse", "review", "control", "candidate"))
            self.assertFalse(close)
        for arm, count in (("rearm", 12), ("overlap", 0)):
            held = [r for name in ("first", "reverse", "review")
                    for r in rows(HERE/f"{name}.jsonl") if r["arm"] == arm and not r["close"]]
            self.assertEqual(len(held), 6)
            for row in held:
                self.assertEqual(row["originals"], ["announced"] + ["closed"]*7)
                self.assertEqual(row["newcomers"], ["ok"]*8)
            self.assertEqual(sum(c-a >= 1000*MS for r in held for a, _, c in r["requests"]), count)

    def test_lean_cutoff(self):
        samples = []
        for delta in (-1, 0, 1):
            for s, m in ((50*MS+delta, 200*MS), (40*MS, 250*MS+delta)):
                samples.append(((s, m, 50*MS), 0, 1000*MS+delta))
        self.assertEqual(replay.certify(samples), [1000*MS+i for i in (-1, -1, 0, 0, 1, 1)])
        with self.assertRaisesRegex(ValueError, "last decision"):
            replay.certify([((50*MS, 200*MS, 25*MS), 0, 850*MS-1)])

    def test_release_and_confirmation(self):
        for tag, field in (("C", 4), ("D", 6), ("P", 1), ("T", 5), ("R", 2)):
            with self.subTest(tag=tag):
                row = next(rows(HERE/"candidate.jsonl"))
                owner = replay.pair.accepted(row["events"])[1][1]
                event = next(e for e in row["events"] if e[0] == tag and (tag != "C" or e[2] == owner))
                event[field] = 0
                with self.assertRaises(ValueError):
                    replay.trace(row)

    def test_empty_gap_resets_notice(self):
        row = next(rows(HERE/"gap_trace.jsonl"))
        row["scans"][3][1] = row["stamps"][-1][0]-1
        with self.assertRaisesRegex(ValueError, "unprotected notice"):
            gap.check(row, protected=True)

    def test_arrival_between_polls(self):
        row = next(rows(HERE/"replacement.jsonl"))
        self.assertLess(replacement.check(row, True), 50)
        row["scans"][5][1] = row["stamps"][-1][0]-1
        with self.assertRaises(ValueError):
            replacement.check(row, True)
