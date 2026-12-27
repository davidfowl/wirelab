"""The recorded series is complete, and the numbers in the README follow from it."""
from collections import Counter
import csv
from pathlib import Path
from statistics import median
import unittest

HERE = Path(__file__).parent
ARMS = [f"{kind} {arm}" for kind in ("AOT", "JIT") for arm in ("before", "before again", "after")]
CASES = ("4 open", "1000 open")


def rows(name):
    with open(HERE / name) as file:
        return list(csv.DictReader(file))


def ratios(field, kind, case):
    """After over the mean of the two controls, for each round."""
    cell = {(row["round"], row["server"]): float(row[field]) for row in rows("trials.csv") if row["case"] == case}
    return [2 * cell[turn, f"{kind} after"] / (cell[turn, f"{kind} before"] + cell[turn, f"{kind} before again"])
            for turn in "12345"]


class Continuations(unittest.TestCase):
    def test_every_start_is_there_once(self):
        seen = Counter((row["round"], row["case"], row["server"]) for row in rows("trials.csv"))
        self.assertEqual(seen, Counter((turn, case, arm) for turn in "12345" for case in CASES for arm in ARMS))

    def test_less_is_allocated(self):
        got = {(row["build"], row["handler"]): int(row["bytes_per_get"]) for row in rows("allocated.csv")}
        for handler in ("full", "projected"):
            self.assertAlmostEqual(got["before", handler] - got["after", handler], 96, delta=3)

    def test_less_is_held_with_many_open(self):
        for kind in ("AOT", "JIT"):
            self.assertLess(max(ratios("after_kib", kind, "1000 open")), 1)
        self.assertAlmostEqual(median(ratios("after_kib", "AOT", "1000 open")), .90, places=2)

    def test_cpu_did_not_rise(self):
        for kind in ("AOT", "JIT"):
            for case in CASES:
                self.assertLessEqual(median(ratios("cpu_us", kind, case)), 1)


if __name__ == "__main__":
    unittest.main()
