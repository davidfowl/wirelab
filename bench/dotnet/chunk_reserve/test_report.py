import json
from pathlib import Path
import unittest

from .report import benchmark, compare, processes

SAVED = Path(__file__).parent / "results"


class Replay(unittest.TestCase):
    def setUp(self):
        self.meta = json.loads((SAVED / "builds.json").read_text())
        self.rows = list(map(json.loads, (SAVED / "process.jsonl").read_text().splitlines()))
        self.bdn = json.loads((SAVED / "1-stock.json").read_text())["Benchmarks"]

    def test_complete(self):
        self.assertEqual(len(processes(self.meta, self.rows)), 192)
        self.assertEqual(len(benchmark(self.bdn)), 6)

    def test_launches(self):
        for rows in (self.rows[:-1], self.rows[::-1], self.rows + self.rows[:1]):
            with self.assertRaises(ValueError):
                processes(self.meta, rows)
        self.rows[0]["library"] = self.meta["builds"]["aligned"]["Http11.dll"]
        with self.assertRaises(ValueError):
            processes(self.meta, self.rows)

    def test_driver(self):
        self.meta["builds"]["stock"]["Http11.Benchmarks.dll"] = "a" * 64
        with self.assertRaises(ValueError):
            processes(self.meta, self.rows)

    def test_counters(self):
        s = self.rows[0]["samples"][-1]
        for key in s:
            old, s[key] = s[key], 1 if key == "peakBytes" else 0
            with self.assertRaises(ValueError, msg=key):
                processes(self.meta, self.rows)
            s[key] = old

    def test_repeat(self):
        with self.assertRaises(ValueError):
            benchmark(self.bdn[1:] + self.bdn[1:2])

    def test_iterations(self):
        m = next(m for m in self.bdn[0]["Measurements"]
                 if (m["IterationMode"], m["IterationStage"]) == ("Workload", "Actual"))
        for key, value in (("Nanoseconds", float("nan")), ("Operations", 1), ("IterationIndex", 6)):
            old, m[key] = m[key], value
            with self.assertRaises(ValueError):
                benchmark(self.bdn)
            m[key] = old

    def test_threshold(self):
        def signal(n, cpu, wall):
            baseline = dict(cpuTicks=100, elapsedTicks=100)
            slower = dict(cpuTicks=cpu, elapsedTicks=wall)
            return compare([(baseline, slower)] * n + [(baseline, baseline)] * (8 - n))[-1]
        self.assertTrue(signal(7, 106, 106))
        self.assertFalse(signal(6, 106, 106))
        self.assertFalse(signal(8, 105, 106))
        self.assertFalse(signal(8, 106, 105))

    def test_mismatched_denominator(self):
        row = self.bdn[0]
        original = benchmark(self.bdn)[3][0]
        for m in row["Measurements"]:
            if (m["IterationMode"], m["IterationStage"]) == ("Workload", "Actual"):
                m["Operations"] *= 2
        with self.assertRaises(ValueError):
            benchmark(self.bdn)
        row["Memory"]["TotalOperations"] *= 2
        self.assertEqual(benchmark(self.bdn)[3][0], original / 2)

    def test_allocation_metric(self):
        self.bdn[0]["Memory"]["BytesAllocatedPerOperation"] += 1
        with self.assertRaises(ValueError):
            benchmark(self.bdn)

    def test_both_captures(self):
        for folder in (SAVED, SAVED.parent / "integration"):
            with self.subTest(folder=folder):
                with (folder / "process.jsonl").open() as log:
                    processes(json.loads((folder / "builds.json").read_text()), map(json.loads, log))
                for i, arm in enumerate(("stock", "aligned", "aligned", "stock"), 1):
                    benchmark(json.loads((folder / f"{i}-{arm}.json").read_text())["Benchmarks"])
