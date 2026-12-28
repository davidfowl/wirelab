"""Check the last possible round without rerunning any traffic."""
from collections import Counter
import gzip
import json
from pathlib import Path
import unittest

from . import cutoff, model


class Cutoff(unittest.TestCase):
    def test_boundary(self):
        exact = [cutoff.boundary(i) for i in range(1, 41)]
        self.assertEqual(exact[0], -170_000_000)
        self.assertEqual(exact[-1], 1_000_000_000)
        early = [t - 1 for t in exact]
        self.assertEqual(cutoff.first_lost([exact] * 8), 1)
        self.assertIsNone(cutoff.first_lost([exact] * 7 + [early]))
        final = early[:-1] + exact[-1:]
        self.assertEqual(cutoff.first_lost([exact] * 7 + [final]), 40)
        # The initial leader falls behind. Another path can still finish.
        first = [exact[0] - 2] + exact[1:]
        paths = [first, early] + [exact] * 6
        self.assertIsNone(cutoff.first_lost(paths))
        cutoff.cross_check([(paths, None), ([final] * 8, 40), ([exact] * 8, 1)])
        with self.assertRaisesRegex(ValueError, "short interval"):
            cutoff.first_lost([exact[:1] + early[1:]] * 8)
        with self.assertRaisesRegex(ValueError, "client count"):
            cutoff.first_lost([exact] * 7)

    def test_orders(self):
        prior, rounds = cutoff.report(cutoff.PRIOR)
        self.assertEqual(prior, Counter({"pass": 180, "untraced": 77, "timely attempt": 9}))
        self.assertEqual((sum(rounds.values()), rounds[40]), (58, 3))
        current, rounds = cutoff.report(cutoff.CURRENT)
        self.assertEqual(current, Counter({"pass": 17, "untraced": 1}))
        self.assertEqual(rounds, Counter([11, 39, 11, 29, 16, 35]))

    def test_phases(self):
        row = next(r for r, traced in cutoff.history.orders(cutoff.CURRENT) if traced and not r["passed"])
        trace = row["trace"]
        self.assertEqual(cutoff.inspect(row)[1], 11)
        self.assertEqual(cutoff.phases(trace, 11), {"before attempt": 6, "before verified": 2})
        # Move a verification across the cutoff within its legal interval.
        c = trace["clients"][3]
        at = trace["waiter"]["start"] + cutoff.boundary(11)
        for delta, count in ((0, 2), (-1, 1)):
            c["verified"][10] = at + delta
            self.assertEqual(cutoff.inspect(row)[1], 11)
            self.assertEqual(cutoff.phases(trace, 11)["before verified"], count)
            self.assertFalse(row["passed"])

    def test_receipts(self):
        with gzip.open(Path(__file__).with_name("receipt-budget-reverse.jsonl.gz")) as stream:
            row = json.loads(next(stream))
        lost, results = cutoff.receipts(row)
        self.assertEqual(lost, 30)
        self.assertEqual([i for i, *_ in results], [0, 1, 3, 5, 6])
        self.assertTrue(all(lo <= hi < 0 < checked for _, lo, hi, checked in results))
        # Shift one receipt within that response, keeping the two clock
        # samples, every actual client timestamp and the missed deadline.
        trace = row["trace"]
        port = str(trace["clients"][0]["port"])
        _, hi = cutoff.receipt_budget.stamps.offsets(trace["before"], trace["after"])
        trace["packets"][port][lost] = trace["waiter"]["start"] + cutoff.boundary(lost) + hi + 1
        again, shifted = cutoff.receipts(row)
        self.assertEqual(again, lost)
        self.assertEqual(shifted[0][1], 1)
        self.assertEqual(shifted[1:], results[1:])
        self.assertFalse(row["passed"])

    def test_interleavings(self):
        model.check("safe", module="Cutoff")
        for mode in ("one", "skip", "evict"):
            with self.subTest(mode=mode):
                model.check(mode, "lost = TRUE", "replied = TRUE", module="Cutoff")
