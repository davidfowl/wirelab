"""Replay the aggregate verdicts. Socket identities stay in the private live run."""
import json
from pathlib import Path
import unittest

from . import progress

RESULTS = Path(__file__).parent / "results"
ORDERED = "0f89f69f3f62ae18f576c79e37fdf915617650c2"
REVISION = "f8284d29eb76ff7e8d14ee205970e9ddcc73fb32"


def read(name):
    return [json.loads(line) for line in (RESULTS / name).read_text().splitlines()]


class Captures(unittest.TestCase):
    def test_original_failures(self):
        header, *rows = read("before-reuse.jsonl")
        self.assertEqual(header["revision"][:8], "c50acb2e")
        for r, case in zip(rows, progress.cases(), strict=True):
            self.assertEqual({k: r[k] for k in case}, case)
            self.assertFalse(r["passed"] or r["complete"])
            if case["logged"]:
                self.assertEqual(r["replies"], 5248)
                self.assertIsNone(r["pressure_slots"])
            else:
                self.assertEqual(r["error"], "ConnectionRefusedError")

    def check_run(self, name, revision):
        header, *rows = read(name)
        self.assertEqual(header["revision"], revision)
        self.assertEqual((header["slots"], header["server"]), (128, "csharp"))
        self.assertEqual(len(set(header["cpus"])), 2)
        self.assertNotEqual(header["builds"]["ordinary"], header["builds"]["logged"])
        for row, case in zip(rows, progress.cases(), strict=True):
            self.assertEqual({k: row[k] for k in case}, case)
            self.assertTrue(row["passed"] and progress.passed(row, 128))
            self.assertEqual(row["verified"], 5248)
            self.assertEqual(row["eofs"], 0)
            self.assertEqual(row["announced"], row["reconnects"])
            self.assertGreater(row["announced"], 0)
            for key in ("waiter_ms", "client_cpu_ms", "close_to_reconnect_ms", "verify_p99_ms"):
                self.assertGreater(row[key], 0)
            if case["logged"]:
                self.assertEqual((row["pressure_slots"], row["dispatches"]), (128, 5249))
                self.assertIn(row["pressure_source"], ("handover", "queued"))
                self.assertAlmostEqual(row["start_to_accept_ms"] + row["accept_to_reply_ms"],
                                       row["waiter_ms"], delta=.000501)
            else:
                self.assertGreater(row["server_cpu_ms"], 0)
                self.assertGreater(row["peak_kib"], 0)

    def test_runs(self):
        self.check_run("reuse.jsonl", REVISION)
        self.check_run("reuse-repeat.jsonl", REVISION)
        self.check_run("ordered.jsonl", ORDERED)
        self.check_run("ordered-repeat.jsonl", ORDERED)

    def test_idle(self):
        rows = read("silent.jsonl") + read("ordered-silent.jsonl")
        self.assertEqual(len(rows), 4)
        for row in rows:
            for field in ("silent_ms", "after_reply_ms", "partial_ms"):
                self.assertTrue(0 < row[field] < 1000)
            self.assertGreaterEqual(row["only_idle_eof_ms"] + 1, 100)
            self.assertTrue(10 <= row["rejected_ticks"] < 100)
