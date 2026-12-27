"""Reject broken schedules, controls and measurements before reporting."""
import json
import unittest

from .report import HERE, read


class Sustained(unittest.TestCase):
    def setUp(self):
        self.trials = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))
        self.idle = list(map(json.loads, (HERE / "idle.jsonl").read_text().splitlines()))

    def test_archive(self):
        active, idle = read(self.trials, self.idle)
        self.assertEqual(sum(r["checked"] for r in active.values()), 2_592_000)
        self.assertEqual(sum(r["checked"] for r in idle.values()), 18_000)

    def test_schedule(self):
        with self.assertRaises(ValueError):
            read(self.trials[:-1], self.idle)
        with self.assertRaises(ValueError):
            read(self.trials, self.idle[::-1])
        self.trials[1]["cohort"] = 1
        with self.assertRaises(ValueError):
            read(self.trials, self.idle)

    def test_control(self):
        for row in self.trials:
            if row["server"] == "repeat":
                row["app"] = "0" * 64
        with self.assertRaises(ValueError):
            read(self.trials, self.idle)

    def test_replies_and_clocks(self):
        self.trials[0]["checked"] -= 1
        with self.assertRaises(ValueError):
            read(self.trials, self.idle)
        self.trials[0]["checked"] += 1
        self.trials[0]["release_us"][1] = 0
        with self.assertRaises(ValueError):
            read(self.trials, self.idle)
