"""Check native binaries, paired totals and every cohort before comparing results."""
from fractions import Fraction
from itertools import permutations
from statistics import median
import subprocess
import unittest

from ..build import ROOT
from .report import HERE, NAMES, PHASES, ROUNDS, grade, orders, paired, read, records, response


class Native(unittest.TestCase):
    def setUp(self):
        self.trials = records(HERE / "trials.jsonl")
        self.idle = records(HERE / "idle.jsonl")
        self.prompt = records(HERE / "prompt.jsonl")

    def test_orders_and_counts(self):
        self.assertCountEqual(orders(), permutations(NAMES))
        rows, quiet = read(self.trials, self.idle)
        self.assertEqual(sum(r["checked"] for r in rows.values()), 5_184_000)
        self.assertEqual(sum(r["checked"] for r in quiet.values()), 36_000)
        self.assertEqual(sum(int(r["requests"]) for r in response(self.prompt).values()), 360_000)

    def test_missing_or_reordered(self):
        with self.assertRaises(ValueError):
            read(self.trials[:-1], self.idle)
        with self.assertRaises(ValueError):
            read(self.trials, self.idle[::-1])
        self.trials[1]["cohort"] = 1
        with self.assertRaisesRegex(ValueError, "cohort"):
            read(self.trials, self.idle)

    def test_same_native_executable(self):
        for row in self.trials + self.idle:
            row["app"] = self.trials[0]["app"]
        with self.assertRaisesRegex(ValueError, "controls"):
            read(self.trials, self.idle)

    def test_quiet_uses_other_library(self):
        self.idle[1]["library"] = self.idle[0]["library"]
        with self.assertRaisesRegex(ValueError, "changed build"):
            read(self.trials, self.idle)

    def test_probe_build(self):
        for row in self.prompt:
            row["build_id"] = self.prompt[0]["build_id"]
        with self.assertRaisesRegex(ValueError, "native probe"):
            response(self.prompt)

    def test_clocks(self):
        self.trials[0]["dispatch_us"][1] = self.trials[0]["release_us"][-1] + 1
        with self.assertRaises(ValueError):
            read(self.trials, self.idle)

    def test_aggregate_within_each_round(self):
        rows, _ = read(self.trials, self.idle)
        # A cheap first cohort has a much larger relative change. Its
        # percentage cannot be averaged with those of the two costly ones.
        for (i, name, c), row in rows.items():
            row["cpu_ns"] = ((1, 6, 3) if c == 1 else (9, 8, 11))[NAMES.index(name)]
        values, controls = paired(rows, PHASES["all"], "cpu_ns")
        self.assertEqual(values, [Fraction(22, 22)] * len(ROUNDS))
        self.assertEqual(controls, [Fraction(25, 19)] * len(ROUNDS))

    def test_cpu_band(self):
        rows, _ = read(self.trials, self.idle)
        ratios = [median(paired(rows, cohorts, "cpu_ns")[0]) for cohorts in PHASES.values()]
        ratios += [Fraction(9, 10), Fraction(11, 10), Fraction(91, 100)]
        self.assertEqual(list(map(grade, ratios[-3:])), ["lower", "higher", "tie"])
        result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
            ROOT / "bench/scale/targets/Ratio.lean",
            *(f"{r.numerator}/{r.denominator}" for r in ratios)], text=True, timeout=60)
        self.assertEqual(result.splitlines(), list(map(grade, ratios)))
