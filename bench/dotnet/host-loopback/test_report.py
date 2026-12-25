"""Synthetic launch histories at the #149 repetition and magnitude boundaries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase

if __package__:
    from . import report
else:
    import report


def series():
    for tier in ("default", "disabled"):
        for i in range(8):
            for side in (("after", "before") if i % 2 else ("before", "after")):
                yield dict(tier=tier, pair=i+1, build=side, server_cpu=1, client_cpu=0,
                           requests=4096, warmup=2048, cpu_ns=4096000, wall_ns=8192000,
                           client_cpu_ns=2000000, client_wait_ns=1000000, allocated_bytes=8192,
                           peak_rss_bytes=2**24, p50_ns=1000, p99_ns=2500, worker_wait_ns=None,
                           throttled_ns=0, meter_sha="1"*64, store_sha="2"*64, request_sha="3"*64,
                           meter=dict(start_ns=0, end_ns=20000000, worker_wait_ns=None,
                                      allocated_bytes=8192, peak_rss_bytes=2**24),
                           library_sha=("4" if side == "before" else "5")*64)


def slow(rows, tier, cpu, wall):
    for row in rows:
        if row["tier"] == tier and row["build"] == "after":
            for key, changes in (("cpu_ns", cpu), ("wall_ns", wall)):
                row[key] = row[key] * (100 + changes[row["pair"]-1]) // 100


class Report(TestCase):
    def setUp(self):
        self.rows = list(series())

    def test_counter_and_binary_identity(self):
        manifest = {"sha256": {r["build"]: {"Store.dll": r["store_sha"], "Http11.dll": r["library_sha"]}
                               for r in self.rows}}
        report.samples(self.rows, manifest)
        manifest["sha256"]["before"]["Http11.dll"] = "9" * 64
        with self.assertRaises(ValueError):
            report.samples(self.rows, manifest)
        for field in ("allocated_bytes", "worker_wait_ns", "peak_rss_bytes", "end_ns"):
            rows = list(series())
            rows[2]["meter"][field] = 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.samples(rows)

    def test_impossible_duration(self):
        for change in (dict(wall_ns=1), dict(p99_ns=8192001), dict(meter=None)):
            rows = list(series())
            rows[0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                report.samples(rows)

    def test_order_and_count(self):
        r = self.rows
        for rows in (r[:-1], r + r[-1:], [r[0]] + r[:-1], r[16:] + r[:16],
                     r[:2] + r[3:1:-1] + r[4:]):
            with self.assertRaises(ValueError):
                report.samples(rows)

    def test_reject_invalid_launch(self):
        for change in (dict(error="timeout"), dict(warmup=0), dict(requests=4095),
                       dict(allocated_bytes=-1), dict(worker_wait_ns=-1), dict(p99_ns=999),
                       dict(cpu_ns=0), dict(client_wait_ns=True), dict(server_cpu=0),
                       dict(client_cpu=3), dict(library_sha="6"*64), dict(meter_sha="7"*64),
                       dict(request_sha="8"*64), dict(store_sha="9"*64), dict(request_sha="")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                report.samples(self.rows[:-1] + [dict(self.rows[-1], **change)])
        for key in self.rows[0]:
            altered = self.rows[0].copy()
            del altered[key]
            with self.subTest(missing=key), self.assertRaises(ValueError):
                report.samples([altered] + self.rows[1:])
        with self.assertRaises(ValueError):
            report.samples(dict(row, library_sha="4"*64) for row in self.rows)

    def test_joint_losses_and_strict_threshold(self):
        for cpu, wall, count, flag in [
                ([0]+[6]*7, [6]*7+[0], 6, False),
                ([4]*4+[6]*4, [7]*8, 8, False),
                ([6]*8, [5]*8, 8, False),
                ([6]*8, [6]*7+[0], 7, True)]:
            rows = list(series())
            slow(rows, "default", cpu, wall)
            with self.subTest(cpu=cpu, wall=wall):
                self.assertEqual(report.compare(report.samples(rows), "default")[2:], (count, flag))

    def test_pair_ratios_not_ratio_of_medians(self):
        for row in self.rows:
            if row["pair"] > 4:
                row["cpu_ns"] *= 10
        slow(self.rows, "default", [0]*4+[20]*4, [0]*8)
        self.assertEqual(report.compare(report.samples(self.rows), "default")[0], 10)

    def cli(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in self.rows))
            return subprocess.run([sys.executable, report.__file__, str(path)],
                                  capture_output=True, text=True, timeout=10)

    def test_cli_preserves_both_tiers_and_missing_waits(self):
        self.rows[0]["worker_wait_ns"] = self.rows[0]["meter"]["worker_wait_ns"] = 3000000
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("1.000 us/req", "2.00 B/req", "500000.0 req/s", "p99 2.500 us",
                     "worker wait unavailable", "3.000 ms (1/8 measured)", "client wait 1.000 ms"):
            self.assertIn(text, result.stdout)
        slow(self.rows, "disabled", [8]*8, [9]*8)
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("disabled", result.stderr)
        self.assertIn("0/8 pairs", result.stdout)
        self.assertIn("8/8 pairs", result.stdout)
        self.rows.pop()
        self.assertEqual(self.cli().returncode, 2)
