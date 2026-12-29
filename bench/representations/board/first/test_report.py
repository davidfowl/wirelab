from collections import Counter
from pathlib import Path
import unittest

from .report import effects, probe_range, read, validate
from .run import schedule


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = read(Path(__file__).with_name("trials.jsonl"))

    def test_complete(self):
        self.assertEqual(len(self.rows), 350)
        validate(self.rows)
        for bad in (self.rows[1:], self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_balance(self):
        orders = [[arm for i, name, mode, arm in schedule()
                   if i == batch and name == "put" and mode == "ordinary"] for batch in range(1, 9)]
        self.assertEqual(orders[4:], [order[::-1] for order in reversed(orders[:4])])
        for column in zip(*orders[:4]):
            self.assertEqual(len(set(column)), 4)
        pairs = Counter(pair for order in orders[:4] for pair in zip(order, order[1:]))
        self.assertEqual(len(pairs), 12)

    def test_revalidation(self):
        row = next(r for r in self.rows if r["case"] == "revalidate")
        row["counts"] = {"PUT": 400, "GET": 3200}
        with self.assertRaisesRegex(ValueError, "counts"):
            validate(self.rows)

    def test_repeat(self):
        row = next(r for r in self.rows if r["arm"] == "repeat")
        row["build"] = self.rows[0]["build"]
        with self.assertRaisesRegex(ValueError, "binary change"):
            validate(self.rows)

    def test_collection(self):
        self.rows[-1]["collected"]["collections"] = self.rows[-1]["held"]["collections"]
        with self.assertRaisesRegex(ValueError, "missing collections"):
            validate(self.rows)

    def test_probe_pairs(self):
        self.assertEqual(probe_range([20, 10, 40], [11, 9, 42]), "-1.00 [-9.00,+2.00]")

    def test_denominators(self):
        self.assertEqual(effects(125, 90, 110, 80), (-20, -20, 20))
