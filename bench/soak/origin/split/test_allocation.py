"""Use synthetic counters with simulated and retained offer schedules."""
import json
from pathlib import Path
from unittest import TestCase

from ..test_continuous import uninterrupted
from ..test_demand import timed_window
from .allocation import score


class Allocation(TestCase):
    def test_target_schedule_over_ten_minutes(self):
        payload = 1_649_416_500
        allowance = 5_898_240_000
        result = score(uninterrupted(), dict(checked=120_000, burst_checked=0),
                       123, 123 + payload + allowance)
        self.assertEqual(result, dict(allocated_bytes=payload + allowance, payload_bytes=payload,
                                      checked=120_000, allowance_bytes=allowance, misses=[]))

    def test_half_load_checks_the_same_offers_over_twice_the_time(self):
        row = dict(timed_window(), rate=100, seconds=60)
        for lane in row["lanes"]:
            for turn in lane["turns"]:
                turn[2] += turn[0] * 5_000_000
                turn[3] += turn[0] * 5_000_000
        summary = dict(checked=6000, burst_checked=58 * 16)
        payload = 75 * 1_099_611 + 58 * 16 * (4 << 20)
        limit = payload + 6000 * (96 << 10)
        self.assertEqual(score(row, summary, 0, limit)["misses"], [])
        self.assertTrue(score(row, summary, 0, limit + 1)["misses"])

    def test_retained_three_seconds_exclude_refused_and_missed_uploads(self):
        path = Path(__file__).parents[1] / "retained" / "csharp.jsonl"
        batch, summary = map(json.loads, path.read_text().splitlines())
        # Historical traffic only. These allocation readings are invented
        # to test the exact boundary, including seven checked burst POSTs.
        payload = 14 * (1 + 300_000) + 13 * (1000 + 65_536) + 7 * (4 << 20)
        limit = payload + 403 * (48 << 10)
        result = score(batch["offers"], summary, 77, 77 + limit)
        self.assertEqual(result["payload_bytes"], payload)
        self.assertEqual(result["misses"], [])
        self.assertTrue(score(batch["offers"], summary, 77, 78 + limit)["misses"])

    def test_incomplete_or_impossible_observations(self):
        row = timed_window()
        counts = dict(checked=6000, burst_checked=0)
        for before, after in ((-1, 10**9), (True, 10**9), (0, None), (0, 1e9), (10, 9), (0, 1)):
            with self.subTest(before=before, after=after), self.assertRaises(ValueError):
                score(row, counts, before, after)
        for bad in (dict(checked=6000), dict(burst_checked=0), dict(counts, checked=5999),
                    dict(counts, burst_checked=True), dict(counts, burst_checked=28 * 16 + 1),
                    dict(counts, burst_checked=28 * 16, burst_refused=1)):
            with self.subTest(summary=bad), self.assertRaises(ValueError):
                score(row, bad, 0, 10**10)
        for bad in (dict(row, period=1), dict(row, checked=5999), {}):
            with self.assertRaises(ValueError):
                score(bad, counts, 0, 10**9)

    def test_zero_checked_has_no_denominator(self):
        row = dict(timed_window(), checked=0, attempted=0, skipped=6000,
                   start_lag_p99_ns=None, due_to_check_p99_ns=None)
        for lane in row["lanes"]:
            lane.update(checked=0, attempted=0, skipped=300)
            for turn in lane["turns"]:
                turn[1:] = ["skipped", 30_000_000_000, None]
        with self.assertRaisesRegex(ValueError, "checked steady"):
            score(row, dict(checked=0, burst_checked=16), 0, 10**9)
