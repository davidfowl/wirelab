"""Offline controls for the GET / comparison. No listener or toolchain required."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from .report import ARMS, REQUESTS, WARMUP, report, schedule, validate


def samples(repeat=False):
    # Rounded seconds alone would imply 96,000 rps. Both values below
    # correspond to an actual elapsed time of 0.10000049 seconds.
    return [
        dict(round=n, lanes=lanes, inline=inline, position=pos, arm=arm,
             sha256=str(ARMS.index(arm)) * 64, server_cpus="0,1", client_cpus="2,3",
             warmup=WARMUP, requests=REQUESTS, seconds=0.1, rps=95999.5,
             server_cpu_ns=REQUESTS * 3000, server_us=3.0, client_cpu_ns=REQUESTS * 2000,
             client_us=2.0, p50_us=5.0, p95_us=6.0, p99_us=7.0,
             rss_before_kib=100, rss_after_kib=110, peak_kib=120)
        for n, lanes, inline, pos, arm in schedule(repeat)
    ]


class ReportTests(unittest.TestCase):
    def test_paired_comparison(self):
        rows = samples(True)
        for r in rows:
            if r["arm"] == "runtime":
                cost = 1 if r["round"] <= 5 else 4
                r.update(server_cpu_ns=REQUESTS * 1000 * cost, server_us=float(cost))
        output = StringIO()
        with redirect_stdout(output):
            report(rows)
        results = [line.split()[2:] for line in output.getvalue().splitlines()[2:]]
        self.assertEqual(len(results), 16)
        self.assertEqual([r[1:] for r in results if r[0] == "runtime"],
                         [["1.000", "2.000", "95999.5", "7.0", "120", "5/8", "0/8", "0/8"]] * 4)

    def test_order_and_completeness(self):
        rows = samples()
        validate(rows)
        for invalid in (rows[:-1], rows + rows, rows[::-1], [rows[1]] + rows[1:]):
            with self.assertRaises(ValueError):
                validate(invalid)

    def test_invalid_data(self):
        rows = samples()
        changes = [
            dict(error="failed"), dict(sha256="f" * 64), dict(server_cpus="4,5"),
            dict(inline=False), dict(requests=REQUESTS - 1), dict(warmup=WARMUP + 1),
            dict(server_us=3.001), dict(client_cpu_ns=100), dict(rps=95999.4),
            dict(seconds=float("nan")), dict(p99_us=float("inf")), dict(p95_us=8.0),
            dict(rss_before_kib=0), dict(peak_kib=100),
        ]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([rows[0] | change] + rows[1:])
        for change in (dict(client_cpus="1,2"), dict(sha256="0" * 64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([r | change for r in rows])
