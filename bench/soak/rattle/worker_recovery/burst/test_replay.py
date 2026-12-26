"""A lower ending RSS must not hide the peak inside an upload wave."""
from pathlib import Path
from unittest import TestCase

from bench.soak.rattle.worker_recovery.report import read
from .replay import replay

HERE = Path(__file__).parent


class Bursts(TestCase):
    def setUp(self):
        self.attempts = list(read(HERE, "attempts.csv"))
        self.samples = list(read(HERE, "samples.csv"))

    def check(self):
        return replay(self.attempts, self.samples)

    def test_missing_or_repeated(self):
        with self.assertRaises(ValueError):
            replay(self.attempts[:-1], self.samples)
        with self.assertRaises(ValueError):
            replay(self.attempts, self.samples[:-1])
        self.samples[2] = self.samples[1]
        with self.assertRaises(ValueError):
            self.check()

    def test_high_water(self):
        # A first-period overage survives two subsequent low readings.
        first = self.samples[0]
        excess = first["ceiling_kib"] + 100000
        first["rollup_kib"] = excess
        for row in self.samples[:3]:
            row["high_kib"] = excess
        self.attempts[0]["over_peak"] = 1
        self.assertEqual(self.check()[0]["high"], excess)
        self.samples[2]["high_kib"] -= 1
        with self.assertRaisesRegex(ValueError, "running peak"):
            self.check()
        self.samples[2]["high_kib"] = excess
        self.attempts[0]["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            self.check()

    def test_clock_and_work_controls(self):
        row = self.samples[0]
        for key, value in (("gap_ns", 0), ("rollup_ns", row["span_ns"] + 1),
                           ("observer_cpu_ns", row["client_cpu_ns"] + 1),
                           ("virtual_kib", 0), ("sockets", -1), ("server_cpu_ns", 0),
                           ("slowest_ms", float("inf")), ("samples", 1), ("served", 47), ("free", 0),
                           ("steady_min", 1), ("ceiling_kib", 999999)):
            saved = row[key]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            row[key] = saved

    def test_lost_growth_miss(self):
        self.attempts[0]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.check()

    def test_distinct_builds(self):
        for trial in self.attempts:
            trial["sha256"] = self.attempts[0]["sha256"]
        with self.assertRaisesRegex(ValueError, "identity"):
            self.check()

    def test_recorded_misses(self):
        rows = self.check()
        self.assertEqual(len(rows), 16)
        self.assertEqual([r["misses"] for r in rows], [1, 0, 0, 1] * 2 + [1] * 4 + [1, 1, 0, 0])
        self.assertEqual([r["growth"] > 10 for r in rows], [bool(r["misses"]) for r in rows])
        self.assertFalse(any(r["over"] for r in rows))
        for r in self.samples:
            self.assertEqual((r["sockets"], r["threads"]), (2, 67))
