"""Challenge the exact boundaries and retain the earlier negative matrix."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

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
