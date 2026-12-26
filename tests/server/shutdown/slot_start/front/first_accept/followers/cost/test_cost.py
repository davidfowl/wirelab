"""Pin the two original series and the strict comparison boundary."""
import unittest

from .replay import HERE, estimate, needed, replay


class Sensitivity(unittest.TestCase):
    def test_tie_loses(self):
        self.assertEqual(needed(90, 0, 100, 110), 1)
        self.assertEqual(needed(89, 0, 110, 100), 0)
        self.assertIsNone(needed(120, 90, 100, 110))
        self.assertIsNone(needed(130, 0, 100, 200))

    def test_pairs(self):
        # The same two marginal distributions produce different decisions.
        for start, expected in ((0, False), (12, True)):
            times = [dict(reply=95 if i < 12 else 100, receive=-1,
                          registration_ns=1 if i == start else 0, accepted=10)
                     for i in range(25)]
            self.assertEqual(estimate(times, 100, 100, [])["registration_ns"], expected)

    def test_series(self):
        for series, expected in [("first", [(0,3,3,4,4), (1,1,3,5,5), (2,2,2,2,2), (0,0,3,6,6)]),
                                 ("review", [(1,1,1,5,5), (1,4,5,6,6), (1,1,1,3,3), (0,1,4,6,6)])]:
            rows = replay(HERE.parent / (series + ".jsonl"))
            self.assertEqual([rows[k] for k in sorted(rows)], expected)
