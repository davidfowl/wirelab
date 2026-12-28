"""Offline controls for turnover, clock alignment and deadline attribution."""
import json
from unittest import TestCase
from unittest.mock import patch

from . import capture, report


class Turnover(TestCase):
    def setUp(self):
        with (capture.HERE / "trials.jsonl").open() as log:
            self.pins = json.loads(next(log))
            self.trials = list(map(json.loads, log))
        self.trial = self.trials[0]

    def rows(self):
        return report.rows(self.pins, self.trials)

    def test_reader_pin(self):
        self.pins["reader/Reader.dll"] = "0" * 64
        with self.assertRaises(ValueError):
            capture.validate(self.pins, archived=True)

    def test_launch(self):
        self.trials[1]["binary"] = self.trial["binary"]
        with self.assertRaisesRegex(ValueError, "launch identity"):
            self.rows()

    def test_budget(self):
        self.trials[1]["config"]["GCGen0MaxBudget"] = 200 << 20
        with self.assertRaisesRegex(ValueError, "GC settings"):
            self.rows()

    def test_overlap(self):
        self.trial["groups"][1]["offset"] = 0
        with self.assertRaisesRegex(ValueError, "group clock"):
            self.rows()

    def test_between_groups(self):
        self.trial["groups"][1]["counts"][0][0] += 1
        with self.assertRaisesRegex(ValueError, "between-group"):
            self.rows()

    def test_origin(self):
        before = json.dumps(self.trials)
        first, second, third = self.rows()[:3]
        self.assertEqual(before, json.dumps(self.trials))
        for row in (second, third):
            self.assertEqual(row["calibration"][0] + row["offset"], first["calibration"][0])
            self.assertEqual(capture.relative(row["events"], -row["offset"]), first["events"])
        with (patch.object(capture.entry, "WAVES", capture.WAVES),
              patch.object(capture.pace.clocks, "WAVES", capture.WAVES)):
            for row in (first, second, third):
                lo, hi = report.application.bounds(row)
                go = row["sample_times"][2]
                self.assertEqual(report.window(row)[:2], (go + lo, go + hi))
            third["events"] = first["events"]
            with self.assertRaisesRegex(ValueError, "calibration"):
                report.window(third)

    def test_endpoints(self):
        self.assertEqual(report.partition([0] * 5 + [900, 800, 600, 650, 400]),
                         (100, 250, 300, 200, 250))

    def test_late_pause(self):
        for start, expected in ((52, "never"), (51, "maybe"), (49, "always")):
            self.assertEqual(report.deadline((0, 2, [(start, 60)]), 50, 50, [], []), expected)
            self.assertEqual(report.pauses.overlap(0, 2, 0, 75, start, 60), "always")
