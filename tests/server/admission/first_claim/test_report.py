"""Offline controls using #210 rows as synthetic inputs only."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from ..batch_limit.test_report import capture
from . import report


def pair():
    data = capture("idle")
    data["first"] = data.pop("single")
    return data


def join_polls(data, index):
    row = next(r for r in data["first"]["launches"] if r["count"] == 16)
    old = row["poll_ns"].pop(index)
    row["polls"] -= 1
    for claim in row["claims"]:
        if claim["poll"] == old:
            claim["poll"] = row["poll_ns"][index - 1]
    row["claims"].reverse()  # Input order does not identify the first success.


class Report(TestCase):
    def test_first_only(self):
        with redirect_stdout(StringIO()):
            data = pair()
            join_polls(data, 2)
            report.replay("idle", data)
            data = pair()
            join_polls(data, 1)
            with self.assertRaisesRegex(ValueError, "first successful poll"):
                report.replay("idle", data)

    def test_empty_poll_does_not_expand(self):
        row = dict(poll_ns=[1, 2], claims=[dict(poll=2)] * 2, retirements=2)
        self.assertEqual(report.first_count("idle", row), 2)
        self.assertIsNone(report.first_count("idle", dict(row, retirements=3)))

    def test_pair_checks(self):
        with self.assertRaises(ValueError):
            report.replay("idle", capture("idle"))
        data = pair()
        data["first"]["launches"].pop()
        with self.assertRaises(ValueError):
            report.replay("idle", data)
        data = pair()
        data["first"]["settings"]["client"] += 1
        with self.assertRaises(ValueError):
            report.replay("idle", data)

    def test_failure_retains_both_reports(self):
        data = pair()
        data["stock"]["launches"][0]["kept"] -= 1
        stream = StringIO()
        with redirect_stdout(stream), self.assertRaisesRegex(SystemExit, "incomplete"):
            report.replay("idle", data)
        for arm in ("stock", "first"):
            self.assertIn(arm + " claims on first", stream.getvalue())

    def test_busy_attribution(self):
        row = dict(pressure={}, exception=True, waiter_error=None, retirements=3,
                   survivors=[dict(poll=8), dict(poll=5)], misses=[dict(worker=dict(poll=5))])
        self.assertEqual(report.first_count("busy", row), 2)
        for changes in [dict(retirements=4), dict(inconclusive="missing close"),
                        dict(waiter_error="failed"), dict(misses=[{}], retirements=2)]:
            self.assertIsNone(report.first_count("busy", dict(row, **changes)))
        del row["pressure"]
        self.assertIsNone(report.first_count("busy", row))
