"""Incomplete benchmark records must not turn into a smaller, faster sample."""
import json
from pathlib import Path
import unittest

from bench.idle_fin.gap_report import check, metrics


class Comparison(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).parent / "results/gaps/cpu4.jsonl"
        self.rows = [json.loads(line) for line in path.read_text().splitlines()]

    def test_completed(self):
        self.assertEqual(len(check(self.rows)), 3)
        row = self.rows[0]
        samples = sorted(t for r in row["rounds"] for t in r["latency_ns"])
        self.assertEqual(len(samples), 168)
        self.assertEqual(metrics(row)["latency_p99_us"], samples[-2] / 1000)

    def test_missing_block(self):
        with self.assertRaises(ValueError):
            check(self.rows[:-3])

    def test_stale_pair(self):
        self.rows[-1]["sha256"] = self.rows[-2]["sha256"]
        with self.assertRaises(ValueError):
            check(self.rows)

    def test_failed_close(self):
        self.rows[0]["error"] = "missing EOF"
        with self.assertRaises(ValueError):
            check(self.rows)

    def test_missing_client(self):
        self.rows[0]["rounds"][0]["late_ns"].pop()
        with self.assertRaises(ValueError):
            check(self.rows)
