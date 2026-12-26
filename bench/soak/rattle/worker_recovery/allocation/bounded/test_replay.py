"""Preserve close misses and all three build identities across workload groups."""
from pathlib import Path
from unittest import TestCase

from ..replay import load
from .replay import memory, pairs, verify


class Controls(TestCase):
    def test_raw_limits(self):
        rows = [dict(quiet_kib=q, before_settle_kib=q, peak_kib=67000, high_kib=67000,
                     ceiling_kib=67000) for q in (20000, 22000, 21000)]
        self.assertEqual(memory(rows)["growth_miss"], 0)
        self.assertEqual(memory(rows)["peak_miss"], 0)
        # 10.02% still displays as 10.0%. The middle period sets the late maximum.
        rows[1]["quiet_kib"] += 4
        rows[2]["high_kib"] += 4
        result = memory(rows)
        self.assertEqual((result["growth_miss"], result["peak_miss"]), (1, 1))
        self.assertEqual((result["driver_peak_miss"], result["excess_kib"]), (0, 4))
        rows[1]["before_settle_kib"] = rows[1]["high_kib"] = 67004
        self.assertEqual(memory(rows)["driver_peak_miss"], 1)


class Saved(TestCase):
    def setUp(self):
        self.data = load(Path(__file__).parent)

    def test_complete_records(self):
        trials = verify(*self.data)
        self.assertEqual([len(table) for table in self.data], [24, 72, 216, 18, 48])
        self.assertEqual([r["build"] for r in trials],
                         ["baseline", "first", "bounded", "bounded", "first", "baseline"] * 7)
        for row in trials:
            self.assertEqual(row["over"], row["peak_miss"])
            self.assertGreaterEqual(row["misses"], row["growth_miss"] + row["driver_peak_miss"])

    def test_repeated_binary(self):
        for attempts in (self.data[0], self.data[3]):
            for attempt in attempts:
                if attempt["build"] == "bounded":
                    attempt["sha256"] = attempts[1]["sha256"]
        with self.assertRaisesRegex(ValueError, "coverage or identity"):
            verify(*self.data)

    def test_lost_peak(self):
        bounded = next(a for a in self.data[3] if a["build"] == "bounded")
        bounded["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            verify(*self.data)

    def test_equal_work(self):
        trials = verify(*self.data)
        for reference in ("baseline", "first"):
            pairs(trials, reference)
        trials[0]["served"] -= 1
        with self.assertRaisesRegex(ValueError, "unequal work"):
            pairs(trials, "baseline")
        trials[0]["served"] += 1
        trials[0]["start"] = 5
        with self.assertRaisesRegex(ValueError, "different pair"):
            pairs(trials, "baseline")
