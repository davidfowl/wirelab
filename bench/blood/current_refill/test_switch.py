"""Check the replay against changes to either clock or the selected socket."""
import json
from pathlib import Path
import unittest

from .switch_check import validate


class Switch(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name("switch-first.jsonl")
        self.rows = list(map(json.loads, path.read_text().splitlines()))

    def test_observations(self):
        for row in self.rows:
            self.assertEqual(bool(validate(row)), row["marked"])

    def test_confirmation_cannot_move(self):
        row = self.rows[1]
        row["marks"][2][0] = "C"
        with self.assertRaisesRegex(ValueError, "wrong decision"):
            validate(row)

    def test_switch_requires_two_partial_requests(self):
        row = self.rows[0]
        for mark in row["marks"][1:]:
            mark[-1] = 1
        with self.assertRaisesRegex(ValueError, "missing switch"):
            validate(row)

    def test_checked_count(self):
        row = self.rows[3]
        row["checks_ns"].pop()
        with self.assertRaisesRegex(ValueError, "follow-ups"):
            validate(row)

    def test_late_wake_does_not_shift_target(self):
        row = self.rows[2]
        row["target_ns"] = row["reuse_send_ns"]
        with self.assertRaisesRegex(ValueError, "B target"):
            validate(row)

    def test_waiter_duration(self):
        row = self.rows[1]
        row["duration_ms"] += 1
        with self.assertRaisesRegex(ValueError, "waiter"):
            validate(row)

    def test_send_does_not_prove_reuse(self):
        row = self.rows[0]
        row["passed"] = True
        with self.assertRaisesRegex(ValueError, "wrong verdict"):
            validate(row)
