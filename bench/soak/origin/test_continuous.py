"""Score contiguous windows on one simulated offer clock, without traffic."""
import gzip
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


def nginx_lines(row):
    # Lane order deliberately differs from the order in which offers were due.
    downloads = (0, 1, 16384, 16385, 1000000)
    for index, lane in enumerate(row["lanes"]):
        for sweep, (ordinal, outcome, _, _) in enumerate(lane["turns"]):
            if outcome == "skipped":
                continue
            slot = (index + sweep) % 20
            request = "GET /echo"
            if 14 <= slot < 17:
                request = f"GET /bytes/{downloads[(sweep + slot) % 5]}"
            elif slot >= 17:
                request = "POST /sum"
            status = 503 if outcome == "refused" else 200
            yield f"{ordinal} {request} PASSED 127.0.0.1:8000 {status} {status}\n"


def summary(row):
    result = {key: row[key] for key in (*demand.COUNTS, "start_lag_p99_ns", "due_to_check_p99_ns")}
    return dict(result, server="C#", connections=64, workers=None, nginx="a" * 64, template="b" * 64, drained=True,
                recovery=settled(row["seconds"]), timing=replay.check(row), free=33554432, log_rows=row["attempted"],
                origin_port=8000, attempt_log="".join(nginx_lines(row)),
                proxy=dict(checked=row["checked"], refused=row["refused"]),
                errors=["missed scheduled steady offers"] if row["skipped"] else [],
                burst_checked=16, burst_refused=0, cut=18, resets=100)


class Continuous(TestCase):
    def review(self, row, result):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traffic.jsonl"
            path.write_text(json.dumps(dict(server="C#", offers=row)) + "\n" + json.dumps(result) + "\n")
            return continuous.review(path, 200)

    @patch.object(demand, "PERIODS", 1)
    def test_reduced_workers_cannot_qualify_the_default_profile(self):
        row = uninterrupted()
        result = dict(summary(row), server="Rattle", workers=8)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "control.jsonl"
            path.write_text(json.dumps(dict(server="Rattle", offers=row)) + "\n" + json.dumps(result) + "\n")
            report = continuous.score(path, 200)
            compressed = path.with_suffix(".jsonl.gz")
            compressed.write_bytes(gzip.compress(path.read_bytes()))
            self.assertEqual(continuous.score(compressed, 200), report)
            compressed.write_bytes(compressed.read_bytes()[:-4])
            with self.assertRaises(EOFError):
                continuous.score(compressed, 200)
            self.assertEqual(report["windows"][0]["checked"], 6000)
            self.assertEqual(report["steady_offer_issues"], ["missing or different worker or connection settings"])

    def test_ten_minutes_with_a_late_start_across_the_boundary(self):
        row = uninterrupted()
        self.assertEqual(row["scheduled"], 120000)
        # Due 29.995 s, still entitled to start until 30.095 s.
        row["lanes"][19]["turns"][299][2:] = [30001 * MS, 30010 * MS]
        self.assertEqual(self.review(row, summary(row)), [])

    @patch.object(demand, "PERIODS", 1)
    def test_replay_rejects_another_driver_schedule_with_identical_relative_times(self):
        start = 10 * replay.SECOND
        row = dict(uninterrupted(), start_ns=start, ready_ns=start + MS)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "traffic.jsonl"
            path.write_text(json.dumps(dict(server="C#", offers=row)) + "\n" + json.dumps(summary(row)) + "\n")
            result = continuous.score(path, 200, start_ns=start)
            self.assertEqual(result["steady_offer_issues"], [])
            self.assertEqual((result["start_ns"], result["ready_ns"]), (start, start + MS))
            with self.assertRaises(ValueError):
                continuous.score(path, 200, start_ns=start + 1)

    def test_scheduled_loopback_missed_starts(self):
        path = Path(__file__).with_name("scheduled.jsonl")
        result = continuous.score(path, 200, start_ns=231209211827881)
        self.assertEqual(result["ready_ns"] - result["start_ns"], 3_932_124)
        window, = result["windows"]
        self.assertEqual((window["checked"], window["busy"], window["late"]), (419, 90, 91))
        self.assertIn("window 0: unsent or failed offers", result["steady_offer_issues"])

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
    def test_replay_requires_individual_attempts_even_when_the_summary_matches(self):
        row = uninterrupted()
        result = summary(row)
        self.assertEqual(self.review(row, result), [])
        log = result["attempt_log"]
        first, second, rest = log.split("\n", 2)
        for name, changed in (
            ("missing offer", second + "\n" + rest),
            ("duplicate replaces offer", (first + "\n") * 2 + rest),
            ("wrong route", log.replace("GET /echo", "GET /sum", 1)),
            ("wrong upstream status", log.replace("200 200", "503 200", 1)),
            ("partial line", log.rstrip()),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.review(row, dict(result, attempt_log=changed))
        for change in (dict(origin_port=8001), dict(origin_port="8000"), dict(attempt_log=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.review(row, dict(result, **change))
        for key in ("attempt_log", "origin_port"):
            incomplete = result.copy()
            del incomplete[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                self.review(row, incomplete)

    @patch.object(demand, "PERIODS", 1)
    def test_refusal_belongs_to_one_upload(self):
        row = uninterrupted()
        lane = row["lanes"][17]
        lane["turns"][0][1] = "refused"
        for counts in (row, lane):
            counts["checked"] -= 1
            counts["refused"] = 1
        result = summary(row)
        self.assertEqual(self.review(row, result), [])
        # Offers 17 and 37 are both POST /sum. Swapping their statuses
        # preserves the proxy's totals, including those for this lane.
        lane["turns"][0][1], lane["turns"][1][1] = "checked", "refused"
        with self.assertRaises(ValueError):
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
                self.assertIn("no retained nginx attempt log", continuous.review(MIXED / f"{server}.jsonl", 200))
                retained = MIXED.with_name("retained") / f"{server}.jsonl"
                issues = continuous.review(retained, 200)
                self.assertNotIn("no retained nginx attempt log", issues)
                self.assertIn("window 0: unsent or failed offers", issues)
