"""Changes that leave the original first-accept clocks unchanged."""
import json
from pathlib import Path
import unittest

from .replay import analyze, interval


class Interval(unittest.TestCase):
    def setUp(self):
        self.times = dict(accepted=20, published=24, to_session=12)
        self.record = [0, 1, 1, 4, 2, 11, 20]

    def test_original(self):
        self.assertEqual(interval("first", self.times, self.record), (2, 11, 12))

    def test_wrong_slot(self):
        self.record[0] = 3
        with self.assertRaisesRegex(ValueError, "unexpected yield"):
            interval("first", self.times, self.record)

    def test_control(self):
        with self.assertRaisesRegex(ValueError, "unexpected yield"):
            interval("async", self.times, self.record)

    def test_missing_pause(self):
        with self.assertRaisesRegex(ValueError, "missing thread"):
            interval("first", self.times, [0, 1, 0, 0, 0, 0, 20])

    def test_reversed(self):
        self.record[4:6] = [3, 2]
        with self.assertRaisesRegex(ValueError, "outside"):
            interval("first", self.times, self.record)

    def test_after_session(self):
        self.record[5] = 13
        with self.assertRaisesRegex(ValueError, "outside"):
            interval("first", self.times, self.record)

    def test_late_launcher(self):
        self.record[4] = 5
        with self.assertRaisesRegex(ValueError, "publication"):
            interval("first", self.times, self.record)

    def test_resume_on_launcher(self):
        self.record[3] = 1
        with self.assertRaisesRegex(ValueError, "launcher resumed"):
            interval("first", self.times, self.record)

    def test_unrelated_cycle(self):
        self.record[6] += 1
        with self.assertRaisesRegex(ValueError, "acceptance clock"):
            interval("first", self.times, self.record)

    def test_different_front_worker(self):
        self.assertIsNone(interval("first", self.times, [1, 1, 0, 0, 0, 0, 20]))


class Records(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, Path(__file__).with_name("first.jsonl").read_text().splitlines()))

    def test_launcher(self):
        self.rows[0]["handoff"][0][1] += 1000
        with self.assertRaisesRegex(ValueError, "launcher changed"):
            analyze(self.rows)

    def test_swapped_rows(self):
        samples = self.rows[0]["handoff"]
        samples[0], samples[1] = samples[1], samples[0]
        with self.assertRaisesRegex(ValueError, "acceptance clock"):
            analyze(self.rows)

    def test_different_front_is_counted(self):
        mark = self.rows[0]["handoff"][0]
        mark[:6] = [3, mark[1], 0, 0, 0, 0]
        observed, total = analyze(self.rows)[1, "overlap"]
        self.assertEqual((len(observed), total), (149, 150))
