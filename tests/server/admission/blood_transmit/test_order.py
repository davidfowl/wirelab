"""Independent enumeration of possible receive and transmit instants."""
from itertools import combinations_with_replacement, product
import unittest
from unittest.mock import patch

from . import order


class Order(unittest.TestCase):
    def test_windows(self):
        for a, lo, hi in combinations_with_replacement(range(5), 3):
            for start, end in combinations_with_replacement(range(5), 2):
                possibilities = set()
                for r, tx in product(range(start, end + 1), range(lo, hi + 1)):
                    if r < a:
                        possibilities.add("before_attempt")
                    elif a < r < tx:
                        possibilities.add("between")
                    elif tx < r:
                        possibilities.add("after_tx")
                    else:
                        possibilities.add("unresolved")
                expected = possibilities.pop() if len(possibilities) == 1 else "unresolved"
                self.assertEqual(order.classify(a, lo, hi, start, end), expected)

    def test_ties_and_spanning(self):
        rows = []
        for start, end, label in [(5, 9, "before_attempt"), (11, 19, "between"), (31, 32, "after_tx"),
                                  (5, 10, "unresolved"), (10, 19, "unresolved"), (11, 20, "unresolved"),
                                  (30, 31, "unresolved"), (5, 19, "unresolved"), (21, 29, "unresolved")]:
            rows.append((10, 20, 30, start, end))
            self.assertEqual(order.classify(*rows[-1]), label)
        self.assertEqual(order.prove(rows), len(rows))

    def test_reject_wrong_label(self):
        with patch.object(order, "classify", return_value="between"):
            with self.assertRaisesRegex(ValueError, "decide"):
                order.prove([(10, 20, 30, 5, 19)])

    def test_invalid(self):
        for row in [(2, 1, 3, 4, 5), (1, 3, 2, 4, 5), (1, 2, 3, 5, 4),
                    (-1, 2, 3, 4, 5), (True, 2, 3, 4, 5), (1, 2, 3, 4, 5.0)]:
            with self.assertRaises(ValueError):
                order.classify(*row)

    def test_ordinary_boundaries(self):
        base = 1234
        floor = base + 100_000_000
        rows = [(base, floor + shift, floor + shift + gap)
                for shift in (-1, 0, 1) for gap in (0, 1, 2)]
        # Enumerate discrete selection times instead of using the formula.
        for previous, attempt, lo in rows:
            choices = range(floor, lo + 1)
            self.assertEqual(order.possible(previous, attempt, lo),
                             (any(s < attempt for s in choices), any(attempt < s < lo for s in choices)))
        self.assertEqual(order.prove([], rows), 0)

    def test_wrong_possibility(self):
        with patch.object(order, "possible", return_value=(True, True)):
            with self.assertRaisesRegex(ValueError, "decide"):
                order.prove([], [(0, 68078382, 128967444)])
