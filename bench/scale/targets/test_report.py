from fractions import Fraction
from pathlib import Path
import subprocess
import unittest

from .report import CASES, ROUNDS, checked, compare, read


class CpuTargets(unittest.TestCase):
    def setUp(self):
        self.watch = read("watch.csv")
        self.later = read("csharp-watch.csv")

    def test_lean(self):
        rows = checked(self.watch, self.later)
        self.assertEqual(len(rows), 940)
        ratios, results = [], []
        for series in ROUNDS:
            for case in CASES:
                for server in ("Blood", "Rattle", "C#"):
                    for ref in ("nginx", "nginx x4"):
                        *_, ratio, verdict = compare(rows, series, case, server, ref)
                        ratios.append(f"{ratio.numerator}/{ratio.denominator}")
                        results.append(verdict)
        self.assertEqual(len(results), 90)
        actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                          Path(__file__).with_name("Ratio.lean"), *ratios],
                                         text=True, timeout=90)
        self.assertEqual(actual.splitlines(), results)

    def test_archives(self):
        rows = checked(self.watch, self.later)
        for server, series, wins in (("Blood", "watch", 9), ("Blood", "warm", 3),
                                     ("Rattle", "warm", 2), ("C#", "warm", 4)):
            result = compare(rows, series, "64 KiB", server, "nginx x4")
            self.assertEqual((result[2], result[4]), (wins, "tie"))
        for case in ("3 B", "100 open", "1000 open"):
            self.assertEqual(compare(rows, "warm", case, "C#", "nginx x4")[-1], "lower")
            self.assertEqual(compare(rows, "short", case, "C#", "nginx x4")[-1], "higher")

    def test_matching_changes_the_result(self):
        # Equal marginal medians. Pairing gives three ratios of 1/2.
        rows = {}
        for i, (x, y) in enumerate(zip([1, 2, 4, 8, 16], [2, 4, 8, 1, 16]), 1):
            rows["short", "3 B", i, "Blood"] = Fraction(x)
            rows["short", "3 B", i, "nginx"] = Fraction(y)
        self.assertEqual(compare(rows, "short", "3 B", "Blood", "nginx"),
                         (4, 4, 3, Fraction(1, 2), "lower"))

    def test_incomplete(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            checked(self.watch, self.later[:-1])

    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            checked(self.watch + [self.watch[0]], self.later)

    def test_workload(self):
        self.watch[0]["body_bytes"] = "65536"
        with self.assertRaisesRegex(ValueError, "workload"):
            checked(self.watch, self.later)

    def test_hidden_warmup(self):
        self.later[0]["warmup"] = "20000"
        with self.assertRaisesRegex(ValueError, "warmup"):
            checked(self.watch, self.later)

    def test_rescaling_cpu_preserves_ratio(self):
        before = checked(self.watch, self.later)
        for row in self.watch:
            row["cpu_us_per_request"] = str(Fraction(row["cpu_us_per_request"]) * 10)
        after = checked(self.watch, self.later)
        def example(data):
            return compare(data, "watch", "64 KiB", "Blood", "nginx x4")
        self.assertEqual(example(before)[2:], example(after)[2:])
        self.assertEqual(example(before)[0] * 10, example(after)[0])
