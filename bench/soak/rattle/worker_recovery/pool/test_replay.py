"""Offline controls for the borrowed-handler comparison."""
from pathlib import Path
from unittest import TestCase

from ..report import read
from .replay import small, summarize


class PoolReplay(TestCase):
    def setUp(self):
        folder = Path(__file__).parent
        self.attempts = list(read(folder, "attempts.csv"))
        self.samples = list(read(folder, "samples.csv"))

    def check(self):
        return summarize(self.attempts, self.samples)

    def test_saved_work(self):
        rows = self.check()
        self.assertEqual((len(rows), len(self.samples)), (24, 68))
        for work in ("fixed", "chunks", "tiny", "mixed", "echo", "reconnect"):
            group = [r for r in rows if r["work"] == work]
            self.assertEqual([r["build"] for r in group], ["baseline", "pool", "pool", "baseline"])
            if work != "mixed":
                counts = (960, 0) if work == "reconnect" else (144, 24)
                for row in group:
                    self.assertEqual((row["served"], row["refused"]), counts)

    def test_reconnect_requires_all_replies(self):
        row = next(r for r in self.samples if r["work"] == "reconnect")
        row["served"] -= 1
        with self.assertRaisesRegex(ValueError, "workload counts"):
            self.check()

    def test_missing_driver_wait(self):
        del self.samples[0]["queued_ns"]
        with self.assertRaisesRegex(ValueError, "scheduler"):
            self.check()

    def test_growth_survives_rounding_and_recovery(self):
        # An extra KiB in round two still displays as 10.0% growth.
        for extra in (0, 1):
            peak = 0
            for row, quiet in zip(self.samples[:3], (10000, 11000 + extra, 10000)):
                row["quiet_kib"] = quiet
                peak = max(peak, *(row[k] for k in ("quiet_kib", "before_settle_kib", "peak_kib",
                                                    "rss_kib", "rollup_kib", "hwm_kib")))
                row["high_kib"] = peak
            self.attempts[0]["misses"] += extra
            first = self.check()[0]
            self.assertEqual((first["growth"], first["growth_miss"]), (10.0, extra))

    def test_empty_upload_control(self):
        rows = small(Path(__file__).parent)
        self.assertEqual([r["work"] for r in rows], ["echo"] * 4 + ["empty"] * 4)
        for row in rows:
            self.assertEqual((row["served"], row["refused"]), (144, 24))
            self.assertEqual((row["growth_miss"], row["misses"], row["over"]), (1, 1, 0))
