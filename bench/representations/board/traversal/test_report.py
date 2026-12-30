from collections import Counter
from pathlib import Path
import unittest

from .report import effects, read, validate
from .run import MIXES, schedule


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = read(Path(__file__).with_name("trials.jsonl"))

    def test_complete(self):
        self.assertEqual(len(self.rows), 250)
        validate(self.rows)
        for bad in (self.rows[:-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_orders(self):
        for mix in MIXES:
            orders = [[arm for i, case, layout, mode, arm in schedule()
                       if i == batch and (case, layout) == mix and mode == "ordinary"] for batch in range(1, 9)]
            self.assertEqual(orders[4:], [order[::-1] for order in reversed(orders[:4])])
            for column in zip(*orders[:4]):
                self.assertEqual(len(set(column)), 4)
            pairs = Counter(pair for order in orders[:4] for pair in zip(order, order[1:]))
            self.assertEqual(len(pairs), 12)

    def test_layout(self):
        self.rows[0]["layout"] = "late"
        with self.assertRaisesRegex(ValueError, "order"):
            validate(self.rows)

    def test_mix(self):
        self.rows[0]["counts"]["304"] -= 1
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

    def test_denominators(self):
        self.assertEqual(effects(125, 90, 110, 80), (-36, -20, 20))
