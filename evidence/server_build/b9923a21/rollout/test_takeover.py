"""Recheck the recorded retirement independently of Vigil's event order."""
import json
from pathlib import Path
from unittest import TestCase

from .takeover import validate

HERE = Path(__file__).parent


class Takeover(TestCase):
    def setUp(self):
        self.row = json.loads((HERE / "takeover.json").read_text())
        self.step = self.row["step"]

    def test_original(self):
        self.assertEqual(validate(self.row), (HERE / "takeover.trace").read_text())

    def test_standby_lost_a_writer(self):
        self.step["retained"].pop()
        with self.assertRaisesRegex(ValueError, "writers"):
            validate(self.row)

    def test_only_one_worker_exited(self):
        owner = self.row["workers"][1 - self.step["first_worker"]]
        self.row["events"][owner] = self.step["at_loss"]["events"][owner]
        with self.assertRaisesRegex(ValueError, "incomplete retirement"):
            validate(self.row)

    def test_wrong_death(self):
        self.step["controller_exit"] = 0
        with self.assertRaisesRegex(ValueError, "controller"):
            validate(self.row)

    def test_released_body_too_soon(self):
        self.step["released"] = self.step["fresh"] - 1
        with self.assertRaisesRegex(ValueError, "order"):
            validate(self.row)

    def test_final_balance_hides_early_refund(self):
        self.step["held_after_loss"] = self.step["free"]
        with self.assertRaisesRegex(ValueError, "credit"):
            validate(self.row)

    def test_duplicate_attempt(self):
        self.row["attempts"].append(self.row["attempts"][1])
        with self.assertRaises(ValueError):
            validate(self.row)

    def test_unaccounted_origin_request(self):
        self.row["outcomes"][1]["Completed"] += 1
        with self.assertRaisesRegex(ValueError, "completion"):
            validate(self.row)
