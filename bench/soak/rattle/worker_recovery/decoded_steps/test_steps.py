"""Challenge the exact boundaries and retain the earlier negative matrix."""
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

from ..current_bursts import report
from ..long_run import replay
from ..stage_owners.guard.trial import PLAN
from . import trial


class Steps(unittest.TestCase):
    def test_original_cases_and_cuts(self):
        cases = set(trial.cases())
        self.assertLessEqual(set(trial.BASE()), cases)
        self.assertEqual(len(cases), len(trial.cases()))
        for step in trial.STEPS:
            for kind in (0, 1):
                for delta in (-1, 0, 1):
                    n = step // 2 + delta
                    self.assertTrue(any(r[:3] == (kind, n, step // 4) for r in cases))
                    self.assertTrue(any(r[:3] == (kind, 4194304, n) for r in cases))

    def test_early_and_missing(self):
        for step in trial.STEPS:
            n = step // 2
            self.assertLess(trial.target(n), step)
            early = (1, n, 0, 0, n, step)
            self.assertEqual(trial.previous.violations([early])[0][-1], step - 1)
            self.assertEqual(trial.target(n+1), step)
            missed = (1, n+1, 0, 0, n+1, n+1)
            self.assertFalse(trial.previous.violations([missed]))
            with self.assertRaisesRegex(ValueError, "decoded step"):
                trial.check([missed])

    def test_fixed_changed(self):
        with self.assertRaisesRegex(ValueError, "fixed capacity"):
            trial.check([(0, 4194304, 0, 0, 4194304, 4194305)])

    def test_old_counterexamples_survive(self):
        rows = trial.previous.checked()
        self.assertEqual(len(trial.previous.violations(rows)), 17)

    def test_guard_also_checked(self):
        with redirect_stdout(StringIO()):
            bad = trial.check([(1, 131072, 0, 0, 262144, 262143)])
        self.assertEqual(bad, [("guard", 1, 131072, 0, 262144, 262143)])

    def test_native_pairs(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(trial.capacities(trial.HERE/"edges.csv"), 0)
        self.assertEqual(len(trial.cases()), 160)

    def test_transient_peak_survives_the_last_sample(self):
        self.assertTrue(replay.growth([1000, 1101, 1000])["cold_miss"])
        self.assertFalse(replay.growth([1000, 1100, 1000])["cold_miss"])
        # Keep the real first and last quiet levels. Insert a single
        # middle-period peak above plan but leave the old verdict in place.
        attempts, rows, _ = report.load(trial.HERE/"reverse")
        samples = rows[:3]
        limit = samples[0]["ceiling_kib"]
        samples[1]["peak_kib"] = limit + 1
        for row in samples[1:]:
            row["high_kib"] = limit + 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.verify_trial(samples, attempts[0], work_plan=PLAN,
                                check_counts=replay.check_counts)

    def test_order_and_pins(self):
        with self.assertRaisesRegex(ValueError, "trial order"):
            trial.compare(trial.HERE/"reverse")
        with self.assertRaisesRegex(ValueError, "build mismatch"):
            with patch.dict(trial.PINS, steps=trial.PINS["guard"]):
                trial.compare(trial.HERE/"reverse", reverse=True)

    def test_recorded_failures(self):
        # Both orders miss, for different builds. Distinguish the causes.
        for folder, expected in (("forward", [1, 0, 1, 0]), ("reverse", [0, 0, 1, 0])):
            with redirect_stdout(StringIO()):
                self.assertEqual(trial.compare(trial.HERE/folder, reverse=folder == "reverse"), 1)
            attempts, _, _ = report.load(trial.HERE/folder)
            self.assertEqual([r["cold_miss"] for r in attempts], expected)
            self.assertEqual([r["misses"] for r in attempts], expected)
