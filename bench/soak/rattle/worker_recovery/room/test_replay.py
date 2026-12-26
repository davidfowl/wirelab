"""Challenge the ordinary measurements without changing the original records."""
from unittest import TestCase
from unittest.mock import patch

from .replay import HERE, ORDER, data, verify


class Recovery(TestCase):
    def setUp(self):
        self.attempts, self.samples, self.waves = data(HERE / "records")
        self.digest = (HERE / "sha256").read_text().strip()

    def replay(self):
        return verify(self.attempts, self.samples, self.waves, self.digest)

    def test_both_plans(self):
        results = self.replay()
        self.assertEqual(len(results), len(ORDER))
        self.assertTrue(any(r["over_plan"] and not r["over64"] for r in results))
        self.assertTrue(any(r["cold_miss"] and not r["over_plan"] for r in results))
        self.assertTrue(any(r["workers"] == 9 and r["over_plan"] for r in results))

    def test_lost_evidence(self):
        for row, key, value in (
                (self.attempts[1], "workers", 64),
                (self.attempts[1], "begin_ns", self.attempts[0]["end_ns"] - 1),
                (self.attempts[0], "sha256", "0" * 64),
                (self.samples[0], "threads", 65),
                (self.samples[3], "ceiling_kib", self.samples[3]["empty_kib"] + 65536),
                (self.samples[0], "steady_min", 2),
                (self.samples[0], "sockets", 1),
                (self.samples[0], "driver_ns", 0),
                (self.samples[0], "slowest_ms", 500),
                (self.waves[0], "markers", 7),
                (self.waves[0], "free_before", 1),
                (self.waves[0], "free_after", 0),
                (self.waves[1], "replaced", 8)):
            with self.subTest(key=key), patch.dict(row, {key: value}), self.assertRaises(ValueError):
                self.replay()

    def test_unreported_growth(self):
        first = next(r for r in self.replay() if r["cold_miss"] and not r["over_plan"])
        self.attempts[first["start"]]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.replay()

    def test_cannot_infer_scheduling_from_totals(self):
        # A different credible queue wait is consistent with the same replies.
        self.samples[0]["queued_ns"] += 1
        self.assertEqual(len(self.replay()), len(ORDER))
