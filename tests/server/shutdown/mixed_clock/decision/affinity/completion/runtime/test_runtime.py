"""Preserve the mismatches and exercise the worker clock boundary."""
import json
import unittest

from .replay import HERE, check, replay


def load(name):
    return list(map(json.loads, (HERE / name).read_text().splitlines()))


class Clocks(unittest.TestCase):
    def setUp(self):
        self.controls = load("controls.jsonl")
        self.row = self.controls[0]
        self.trace = self.row["runtime"]["2"]

    def test_controls(self):
        rows = replay(self.controls, controls=True)
        self.assertEqual(sum("error" in r["verdict"] for r in self.controls), 4)
        self.assertIsNone(rows[2]["2"][0]["cpu"])
        sleep, spin = (r["2"][1] for r in rows[-2:])
        self.assertLess(sleep["cpu"][1], 20_000_000)
        self.assertGreaterEqual(spin["cpu"][0], 20_000_000)
        self.assertGreaterEqual(sleep["wall"], 20_000_000)

    def test_wrong_thread(self):
        self.trace["after"]["worker"] += 1
        with self.assertRaisesRegex(ValueError, "changed inside reset"):
            check(self.row, [])

    def test_continuation_can_move(self):
        self.trace["check"]["worker"] += 1
        # Even a plausible positive delta must not be reported.
        gap, reset = check(self.row, [])["2"]
        self.assertIsNone(gap["cpu"])
        self.assertIsNotNone(reset["cpu"])

    def test_marker_outside_bracket(self):
        self.trace["before"]["end"] = self.row["completion"]["2"]["resetStart"] + 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.row, [])

    def test_missing_path(self):
        failed = self.controls[1]
        failed["runtime"]["2"]["before"] = self.trace["before"]
        with self.assertRaisesRegex(ValueError, "skipped path"):
            check(failed, [])

    def test_impossible_cpu(self):
        self.trace["after"]["cpu"] += 1_000_000_000
        with self.assertRaisesRegex(ValueError, "impossible CPU"):
            check(self.row, [])

    def test_wait_reversed(self):
        self.trace["before"]["wait"] = self.trace["after"]["wait"] + 1
        with self.assertRaisesRegex(ValueError, "counter reversed"):
            check(self.row, [])

    def test_charge_can_lag(self):
        # A real charge exceeds the interval. It cannot substitute for
        # the synchronously sampled thread CPU clock.
        gap = check(self.row, [])["3"][0]
        self.assertGreater(gap["charged"], gap["wall"])

    def test_one_tick_can_escape(self):
        gap = check(self.row, [])["2"][0]
        self.trace["check"]["cpu"] += 1
        self.assertEqual(check(self.row, [])["2"][0]["cpu"][0], gap["cpu"][0] - 1)
