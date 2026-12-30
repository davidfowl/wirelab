"""Recorded memory at rest in KiB, 11 periods each, with and without a leak of 4 KiB per connection."""
import json
from pathlib import Path
import unittest

from .level import GROWTH, grew

RUNS = json.loads(Path(__file__).with_name("levels.json").read_text())
WARM = 2


def by_highest(quiet):
    half = len(quiet) // 2
    return max(quiet[half:]) > max(quiet[:half]) * GROWTH


class Level(unittest.TestCase):
    def test_recorded_runs(self):
        for kind, leaks in (("normal", False), ("leak", True)):
            for run in RUNS[kind]:
                self.assertEqual(grew(run[WARM:]), leaks, run)

    def test_the_highest_reading_blamed_normal_runs(self):
        self.assertEqual(sum(by_highest(run[WARM:]) for run in RUNS["normal"]), 3)


if __name__ == "__main__":
    unittest.main()
