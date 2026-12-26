"""Ensure neither comparison can silently lose its controls."""
from pathlib import Path
from unittest import TestCase

from ..report import read
from .replay import check_capacity, load, verify


class Saved(TestCase):
    def setUp(self):
        self.data = load(Path(__file__).parent)

    def test_complete_records(self):
        trials = verify(*self.data)
        self.assertEqual([len(table) for table in self.data], [16, 48, 144, 12, 32])
        self.assertEqual(len(trials), 28)
        self.assertEqual(sum(r["served"] for r in trials), sum(
            r["served"] for table in (self.data[1], self.data[4]) for r in table))
        self.assertEqual([r["refused"] for r in trials if r["work"] == "partial"], [24] * 4)

    def test_swapped_binaries(self):
        # Each comparison still has two valid, internally consistent identities.
        attempts = self.data[3]
        baseline, first = (a["sha256"] for a in attempts[:2])
        for attempt in attempts:
            attempt["sha256"] = first if attempt["build"] == "baseline" else baseline
        with self.assertRaisesRegex(ValueError, "binary changed between comparisons"):
            verify(*self.data)

    def test_capacity(self):
        rows = list(read(Path(__file__).parent, "capacity.csv"))
        timed = {a["sha256"] for a in self.data[0]}
        check_capacity(rows, timed)
        with self.assertRaisesRegex(ValueError, "adapter changed"):
            check_capacity(rows, timed | {rows[0]["sha256"]})
        tiny = next(r for r in rows if (r["build"], r["work"], r["size"]) == ("first", "chunks", 1))
        tiny["capacity"] = 8
        with self.assertRaisesRegex(ValueError, "first-slice capacity"):
            check_capacity(rows, timed)

    def test_wave_and_scheduler(self):
        _, samples, waves, _, extra = self.data
        waves[0]["replaced"] = 8
        with self.assertRaisesRegex(ValueError, "upload turnover"):
            verify(*self.data)
        waves[0]["replaced"] = 0
        for row, key in ((samples[0], "driver_ns"), (extra[-1], "queued_ns")):
            saved = row.pop(key)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "scheduler"):
                verify(*self.data)
            row[key] = saved

    def test_pause_boundary(self):
        row = next(r for r in self.data[4] if r["work"] == "partial")
        for key, wrong in (("prefix_bytes", 7), ("free_during", 1), ("paused_kib", 0),
                           ("after_kib", 0), ("paused_kib", row["wave_peak_kib"] + 1)):
            saved = row[key]
            row[key] = wrong
            with self.subTest(key=key, value=wrong), self.assertRaisesRegex(ValueError, "partial"):
                verify(*self.data)
            row[key] = saved
