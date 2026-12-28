"""Mutations of the original records, including checks this replay cannot make."""
import unittest

from .report import HERE, compare, report, review


class Records(unittest.TestCase):
    def setUp(self):
        self.data = report.load(HERE / "forward")
        self.attempts, self.samples, self.waves = self.data

    def test_outcomes(self):
        forward = review(*self.data)
        reverse = review(*report.load(HERE / "reverse"), reverse=True)
        self.assertEqual([1, 0, 1, 1], [r["release_miss"] for r in forward + reverse])
        self.assertEqual("no increase", forward[1]["second_vs_first"])
        self.assertEqual("increase", reverse[0]["second_vs_first"])

    def test_interval(self):
        self.assertEqual("no increase", compare((7, 8), (6, 7)))
        self.assertEqual("increase", compare((6, 6), (7, 8)))
        self.assertEqual("unknown", compare((6, 7), (7, 8)))

    def test_invalid_observations(self):
        for field, value in (("live", 1), ("drops", 7), ("promotions", 9),
                             ("high", 7), ("low_high", 0), ("ordinary_rss", 0),
                             ("map_ns", 0), ("free_after", 1), ("wait_0", -1)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                changed = [dict(w) for w in self.waves]
                changed[9][field] = value
                review(self.attempts, self.samples, changed)

    def test_distinct_hashes_cannot_be_swapped(self):
        a, b = self.attempts
        a["sha256"], b["sha256"] = b["sha256"], a["sha256"]
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            review(*self.data)

    def test_erase_miss(self):
        self.attempts[0]["cold_miss"] = 0
        with self.assertRaises(ValueError):
            review(*self.data)

    def test_counts_cannot_authenticate_the_observer(self):
        # Eight grants alone would also yield a plausible (but wrong) 8.
        for wave in self.waves[9:]:
            wave["low_high"] = wave["high"] = 8
        self.assertEqual([(8, 8)] * 3, review(*self.data)[1]["bounds"])
