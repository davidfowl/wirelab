"""Protect the controls used to separate admission, capacity and observed RSS."""
from pathlib import Path
from unittest import TestCase

from .replay import compare, load
from . import recovery


class Comparison(TestCase):
    def setUp(self):
        self.series = load(Path(__file__).parent)
        self.attempts, self.samples = self.series["plain"]

    def check(self):
        return list(compare(self.series))

    def test_complete_order(self):
        self.attempts[0], self.attempts[1] = self.attempts[1], self.attempts[0]
        with self.assertRaisesRegex(ValueError, "trial order"):
            self.check()
        self.attempts[0], self.attempts[1] = self.attempts[1], self.attempts[0]
        self.samples.pop()
        with self.assertRaisesRegex(ValueError, "missing period"):
            self.check()

    def test_binaries_match_across_series(self):
        for attempt in self.attempts:
            if attempt["build"] == "baseline":
                attempt["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "changed between modes"):
            self.check()

    def test_sampler_presence(self):
        self.samples[0]["samples"] = 0
        with self.assertRaisesRegex(ValueError, "sampler data in plain"):
            self.check()
        del self.samples[0]["samples"]
        del self.series["sampled"][1][0]["rollup_kib"]
        with self.assertRaisesRegex(ValueError, "missing sampler"):
            self.check()

    def test_missing_clock(self):
        for key in ("queued_ns", "driver_ns"):
            value = self.samples[0].pop(key)
            with self.assertRaisesRegex(ValueError, "scheduler"):
                self.check()
            self.samples[0][key] = value

    def test_mixed_progress(self):
        row = next(s for s in self.samples if s["work"] == "mixed")
        row["served"] = row["steady_max"]
        with self.assertRaisesRegex(ValueError, "impossible steady progress"):
            self.check()

    def test_plain_peak(self):
        excess = self.samples[0]["ceiling_kib"] + 100000
        self.samples[0]["before_settle_kib"] = excess
        for row in self.samples[:3]:
            row["high_kib"] = excess
        self.attempts[0]["misses"] += 1
        self.attempts[0]["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "excess"):
            self.check()
        self.attempts[0]["over_peak"] = 1
        row = self.check()[20]
        self.assertEqual(row["high"], excess)
        self.assertIsNone(row["rollup"])

    def test_saved_comparison(self):
        rows = self.check()
        self.assertEqual(len(rows), 40)
        self.assertEqual(sum(len(periods) for _, periods in self.series.values()), 112)
        self.assertEqual(sum(r["served"] for r in rows), 229061)
        self.assertEqual(sum(bool(r["misses"] or r["over"]) for r in rows), 36)
        self.assertEqual(sum(r["over"] for r in rows), 3)
        self.assertEqual(sum(r["growth"] > 10 for r in rows), 35)
        for row in rows:
            self.assertEqual(row["rss"] is None, row["mode"] == "plain")
            self.assertEqual(row["virtual"] is None, row["mode"] == "plain")
        for _, periods in self.series.values():
            for p in periods:
                self.assertEqual((p["sockets"], p["threads"]), (2, 67))

    def test_different_baselines_on_one_process(self):
        digest = next(r["sha256"] for r in self.attempts if r["build"] == "baseline")
        folder = Path(__file__).parent / "longer"
        record = recovery.replay(folder, digest)
        self.assertEqual((record["first_three"], record["halves"]), (29.6, 2.5))
        self.assertEqual((record["misses"], record["over"]), (0, 0))
        with self.assertRaisesRegex(ValueError, "ordinary binary"):
            recovery.replay(folder, "f" * 64)
