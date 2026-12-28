"""Reject incomplete, mismatched or mislabeled comparisons in archived samples."""
import json
from pathlib import Path
import unittest

from .report import compare, validate


class Replay(unittest.TestCase):
    def setUp(self):
        data = Path(__file__).with_name("trials.jsonl")
        self.rows = [json.loads(line) for line in data.read_text().splitlines()]

    def test_complete(self):
        self.assertEqual(len(self.rows), 252)
        validate(self.rows)
        for bad in (self.rows[1:], self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_reverse_order(self):
        data = Path(__file__).with_name("repeat.jsonl")
        repeat = [json.loads(line) for line in data.read_text().splitlines()]
        self.assertEqual(len(repeat), 36)
        validate(self.rows, repeat)
        with self.assertRaises(ValueError):
            validate(self.rows, repeat[::-1])
        repeat[0]["client"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "binary changed"):
            validate(self.rows, repeat)

    def test_counts(self):
        self.rows[0]["counts"]["PUT"] -= 1
        with self.assertRaisesRegex(ValueError, "counts"):
            validate(self.rows)

    def test_repeat_must_be_stock(self):
        self.rows[2]["build"] = self.rows[1]["build"]
        with self.assertRaisesRegex(ValueError, "binary changed"):
            validate(self.rows)

    def test_collection(self):
        self.rows[-1]["collected"]["collections"] = self.rows[-1]["held"]["collections"]
        with self.assertRaisesRegex(ValueError, "full collections"):
            validate(self.rows)

    def test_pairs(self):
        self.assertEqual(compare([(90, 110, 80), (180, 220, 180), (30, 30, 30)]), (-10, 20))
