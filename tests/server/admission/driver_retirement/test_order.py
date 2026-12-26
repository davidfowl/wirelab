"""Offline checks for retirement relative to verification and the next attempt."""
from itertools import combinations_with_replacement, product
from unittest import TestCase
from unittest.mock import patch

from . import order


def worker(verified, attempt, lower, upper):
    return dict(received=verified, follow=attempt, candidate=lower, decision_ns=upper)


class RetirementOrder(TestCase):
    def test_every_relative_order(self):
        # Four ticks suffice for every ordering and tie among four samples.
        # A label must be strict at every possible instant in the bracket.
        pairs = list(combinations_with_replacement(range(4), 2))
        for (v, a), (lo, hi) in product(pairs, repeat=2):
            positions = set()
            for instant in range(lo, hi + 1):
                if instant in (v, a):
                    positions.add("unresolved")
                elif instant < v:
                    positions.add("before_verify")
                elif instant > a:
                    positions.add("after_attempt")
                else:
                    positions.add("between")
            expected = positions.pop() if len(positions) == 1 else "unresolved"
            sample = worker(v, a, lo, hi)
            with self.subTest(**sample):
                self.assertEqual(order.classify(sample), expected)

    def test_invalid_samples(self):
        sample = worker(1, 4, 2, 3)
        for field in sample:
            missing = sample.copy()
            del missing[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                order.classify(missing)
            for invalid in (-1, True, float(sample[field]), str(sample[field]), None):
                with self.subTest(field=field, value=invalid), self.assertRaises(ValueError):
                    order.classify({**sample, field: invalid})
        for bad in (worker(4, 1, 2, 3), worker(1, 4, 3, 2)):
            with self.subTest(**bad), self.assertRaises(ValueError):
                order.classify(bad)

    def test_lean_replay(self):
        samples = [worker(2, 5, lo, hi) for lo, hi in
                   [(0, 1), (3, 4), (6, 7), (1, 2), (5, 6), (1, 6)]]
        self.assertEqual(order.prove([]), 0)
        self.assertEqual(order.prove(samples), len(samples))

    def test_lean_rejects_inclusive_boundary(self):
        # The decision could coincide with the attempt.
        with patch.object(order, "classify", return_value="between"):
            with self.assertRaisesRegex(ValueError, r"classify 2 5 3 5 = Label\.between\s+is false"):
                order.prove([worker(2, 5, 3, 5)])

    def test_no_cut_requires_strictly_ordered_pauses(self):
        samples = [worker(2, a, 3, 4) for a in (5, 6, 7)]
        self.assertEqual(order.prove(samples, [samples]), 3)
        with self.assertRaisesRegex(ValueError, "is false"):
            order.prove(samples, [samples[::-1]])
