"""Replay the live byte measurements separately from the no-gate baseline."""
import csv
from pathlib import Path
from unittest import TestCase

from bench.soak import run
from bench.soak.rattle.retention import live


def samples():
    with Path(__file__).with_name("live.csv").open() as stream:
        return [{k: v if k == "server" else float(v) if k.endswith("_ms") else int(v)
                 for k, v in row.items()} for row in csv.DictReader(stream)]


def results(rows):
    if len(rows) != len(live.ORDER) * live.ROUNDS:
        raise ValueError("incomplete")
    failed = []
    for start, count in enumerate(live.ORDER):
        part = rows[start * live.ROUNDS:(start + 1) * live.ROUNDS]
        first = part[0]
        for period, row in enumerate(part):
            if (row["start"], row["trims"], row["period"], row["server"]) != (start, count, period, "Rattle"):
                raise ValueError("wrong trial")
            if problem := live.verdict(row):
                raise ValueError(problem)
            if (row["errors"] or row["free"] != run.BUDGET or row["slowest_ms"] > run.SLOWEST * 1000
                    or row["sockets"] > first["sockets"] or row["threads"] > first["threads"]):
                raise ValueError("service or recovery")
            if any(row[field] <= 0 for field in ("active_ns", "server_cpu_ns", "client_cpu_ns", "sweep_cpu_ns")):
                raise ValueError("missing clock")
            if (row["empty_kib"] != first["empty_kib"]
                    or row["ceiling_kib"] != run.PLAN_KIB["Rattle"](first["empty_kib"])):
                raise ValueError("wrong ceiling")
        peak = max(r[k] for r in part for k in ("peak_kib", "before_settle_kib", "quiet_kib", "after_sweep_kib"))
        if peak > first["ceiling_kib"]:
            failed.append((start, "peak"))
        if max(r["quiet_kib"] for r in part[1:]) > first["quiet_kib"] * run.GROWTH:
            failed.append((start, "growth"))
    return failed


class Evidence(TestCase):
    def test_altered_rows(self):
        for key, value in (("held", 0), ("post_free", run.BUDGET - 1), ("post_threads", 68),
                           ("post_sockets", 3), ("trims", 1), ("refused", 7), ("steady_min", 0),
                           ("after_sweep_kib", 100000), ("sweep_cpu_ns", 0)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rows = samples()
                rows[0][key] = value
                results(rows)
        with self.assertRaises(ValueError):
            results(samples()[:-1])

    def test_recorded_misses(self):
        rows = samples()
        self.assertEqual(results(rows), [(n, "growth") for n in (0, 1, 3, 5, 7, 8)])
        for row in rows:
            self.assertEqual((row["sockets"], row["threads"]), (2, 67))
            self.assertEqual((row["post_sockets"], row["post_threads"]), (2, 67))
