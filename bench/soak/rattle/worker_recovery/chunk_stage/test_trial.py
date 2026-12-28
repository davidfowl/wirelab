"""Recompute all recorded decisions, including the misses in the first order."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from . import trial
from .edges import checked, violations


class Trial(unittest.TestCase):
    def test_capacity(self):
        rows = checked()
        bad = violations(rows)
        self.assertEqual(len(bad), 17)
        self.assertEqual({(item[0], item[1]) for item in bad}, {("chunk", 1)})
        with redirect_stdout(StringIO()):
            self.assertEqual(trial.capacities(trial.HERE/"edges.csv"), 1)

    def test_replay(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(trial.compare(trial.HERE/"forward"), 1)
            self.assertEqual(trial.compare(trial.HERE/"reverse", reverse=True), 0)
            self.assertEqual(trial.compare(trial.HERE/"short", short=True), 1)

    def test_disallow_swaps(self):
        with self.assertRaisesRegex(ValueError, "trial order"):
            trial.compare(trial.HERE/"reverse")
        with self.assertRaisesRegex(ValueError, "build mismatch"):
            trial.compare(trial.HERE/"forward", pins=dict(zip(trial.ARMS, reversed(trial.PINS.values()))))
