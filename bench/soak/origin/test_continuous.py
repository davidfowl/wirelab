"""Score contiguous windows on one simulated offer clock, without traffic."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import continuous, demand, replay
from .test_demand import offers
from .test_recovery import settled

MS = 1_000_000
MIXED = Path(__file__).with_name("mixed")


def uninterrupted():
    row = offers()
    row.update(seconds=30 * demand.PERIODS, start_lag_p99_ns=MS, due_to_check_p99_ns=10 * MS)
    for counts in (row, *row["lanes"]):
        for key in demand.COUNTS:
            counts[key] *= demand.PERIODS
    for index, lane in enumerate(row["lanes"]):
        lane["turns"] = [[i, "checked", (5 * i + 1) * MS, (5 * i + 10) * MS]
                         for i in range(index, row["scheduled"], 20)]
    return row


def summary(row):
    result = {key: row[key] for key in (*demand.COUNTS, "start_lag_p99_ns", "due_to_check_p99_ns")}
    return dict(result, server="C#", connections=64, workers=None, nginx="a" * 64, template="b" * 64, drained=True,
                recovery=settled(row["seconds"]), timing=replay.check(row), free=33554432, log_rows=row["attempted"],
                proxy=dict(checked=row["checked"], refused=row["refused"]),
                errors=["missed scheduled steady offers"] if row["skipped"] else [],
                burst_checked=16, burst_refused=0, cut=18, resets=100)


class Continuous(TestCase):
    def review(self, row, result):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traffic.jsonl"
            path.write_text(json.dumps(dict(server="C#", offers=row)) + "\n" + json.dumps(result) + "\n")
            return continuous.review(path, 200)

    def test_ten_minutes_with_a_late_start_across_the_boundary(self):
        row = uninterrupted()
        self.assertEqual(row["scheduled"], 120000)
        # Due 29.995 s, still entitled to start until 30.095 s.
        row["lanes"][19]["turns"][299][2:] = [30001 * MS, 30010 * MS]
        self.assertEqual(self.review(row, summary(row)), [])

    @patch.object(demand, "PERIODS", 2)
    def test_busy_skip_charged_to_the_next_window(self):
        row = uninterrupted()
        lane = row["lanes"][0]
        lane["turns"][299][3] = 30100 * MS
        lane["turns"][300] = [6000, "skipped", 30100 * MS, None]
        for counts in (row, lane):
            counts["checked"] -= 1
            counts["attempted"] -= 1
            counts["skipped"] = 1
        issues = self.review(row, summary(row))
        self.assertTrue(any(s.startswith("window 1:") and "busy" in s for s in issues), issues)
        self.assertFalse(any(s.startswith("window 0:") for s in issues), issues)

    @patch.object(demand, "PERIODS", 2)
    def test_global_p99_hides_one_slow_window(self):
        row = uninterrupted()
        # 61 of 6,000 exceed 100 ms, but only 61 of 12,000 overall.
        for turn in row["lanes"][0]["turns"][300:361]:
            turn[3] += 91 * MS
        issues = self.review(row, summary(row))
        self.assertTrue(any(s.startswith("window 1:") and "p99" in s for s in issues), issues)
        self.assertFalse(any(s.startswith("window 0:") for s in issues), issues)

    @patch.object(demand, "PERIODS", 2)
    def test_missing_or_inconsistent_proxy_summary(self):
        row = uninterrupted()
        for change in ("missing", "counts", "log rows"):
            result = summary(row)
            if change == "missing":
                del result["proxy"]
            elif change == "counts":
                result["proxy"] = dict(checked=11999, refused=1)
            else:
                result["log_rows"] -= 1
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.review(row, result)

    @patch.object(demand, "PERIODS", 1)
    def test_traffic_cannot_hide_a_failed_driver_or_incomplete_shutdown(self):
        row = uninterrupted()
        for change in (dict(errors=["burst failure"]), dict(drained=False), dict(free=0),
                       dict(connections=512), dict(workers=64),
                       dict(recovery=dict(settled(30), observed_ns=35000 * MS + 1))):
            with self.subTest(change=change):
                self.assertTrue(self.review(row, dict(summary(row), **change)))

    @patch.object(demand, "PERIODS", 1)
    def test_false_zero_or_changed_timing_is_inconsistent(self):
        row = uninterrupted()
        result = summary(row)
        for change in (dict(refused=False), dict(timing=dict(result["timing"], busy=1)),
                       dict(proxy=dict(checked=6000, refused=0.0))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.review(row, dict(result, **change))

    def test_clean_short_run_still_misses_duration(self):
        with patch.object(demand, "PERIODS", 2):
            row = uninterrupted()
        self.assertTrue(self.review(row, summary(row)))

    def test_three_second_rehearsals_remain_misses(self):
        for server in ("csharp", "blood", "rattle"):
            with self.subTest(server=server):
                self.assertTrue(continuous.review(MIXED / f"{server}.jsonl", 200))
