from copy import deepcopy
import json
import unittest

from .report import HERE, controls, micro, validate


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = (HERE / "controls.txt").read_text().splitlines()
        self.libraries = controls(self.lines)
        self.rows = [json.loads(s) for s in (HERE / "trials.jsonl").read_text().splitlines()]
        self.bdn = [json.loads(s) for s in (HERE / "bdn.jsonl").read_text().splitlines()]

    def test_archive(self):
        self.assertEqual(len(validate(self.rows, self.libraries)), 24)
        micro(self.bdn, self.libraries)

    def test_wrong_order_or_missing_copy(self):
        for changed in (self.rows[::-1], self.rows[:-1], self.rows + self.rows[-1:]):
            with self.assertRaises(ValueError):
                validate(changed, self.libraries)

    def test_measurement(self):
        for key, value in (("config", "different"), ("dials", 0), ("requests", 39999),
                           ("pss_kib", [0]), ("watch", 0), ("p99_us", -1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate([dict(self.rows[0], **{key: value}), *self.rows[1:]], self.libraries)

    def test_duplicate(self):
        self.rows[3] = deepcopy(self.rows[0])
        with self.assertRaisesRegex(ValueError, "timing"):
            validate(self.rows, self.libraries)

    def test_changed_dll(self):
        for row in self.rows:
            row["hashes"]["scalar"] = self.libraries["stock"]
        with self.assertRaisesRegex(ValueError, "untested library"):
            validate(self.rows, self.libraries)

    def test_negative_control(self):
        self.lines[6] = self.lines[6].replace("wrong bytes", "scalar checks passed")
        with self.assertRaisesRegex(ValueError, "missed repeated byte"):
            controls(self.lines)

    def test_timing_boundary(self):
        self.rows[0]["client"]["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "CPU accounting"):
            validate(self.rows, self.libraries)

    def test_benchmark(self):
        for key, value in (("ns", [1]), ("operations", 1), ("library", self.libraries["scalar"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                micro([dict(self.bdn[0], **{key: value}), *self.bdn[1:]], self.libraries)
