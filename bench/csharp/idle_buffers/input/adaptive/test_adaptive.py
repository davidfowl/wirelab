"""Keep the two input experiments separate, including the latency columns."""
import csv
from pathlib import Path
import unittest

from ...capacity.report import read
from ..burst import schedule
from ..report import read as burst

HERE = Path(__file__).parent


class AdaptiveReader(unittest.TestCase):
    def test_distinct_runs(self):
        for name, parse, blocks in (("trials.csv", read, 12), ("burst.csv", burst, 6)):
            for root in (HERE, HERE / "generated"):
                rows = (root / name).read_text().splitlines()
                self.assertEqual(len(parse(rows, candidate="adaptive")), blocks)
                with self.assertRaises(ValueError):
                    parse(rows, candidate="wait")
            with self.assertRaises(ValueError):
                parse((HERE.parent / name).read_text().splitlines(), candidate="adaptive")

    def test_reverse_repeat(self):
        def launches(name, reverse):
            lines = (HERE / name).read_text().splitlines()
            blocks = burst(lines, candidate="adaptive")
            observed = [(int(row["round"]), int(row["position"]), row["kind"])
                        for row in csv.DictReader(lines)]
            expected = [(n, position, kind)
                        for n, order in enumerate(schedule("adaptive", reverse), 1)
                        for position, kind in enumerate(order, 1)]
            self.assertEqual(len(blocks), 6)
            self.assertEqual(observed, expected)
            return [kind for _, _, kind in observed]

        self.assertEqual(launches("burst.csv", False)[::-1], launches("reversed.csv", True))

    def test_latency_units(self):
        rows = (HERE / "trials.csv").read_text().splitlines()
        blocks = read(rows, candidate="adaptive")
        for row in csv.DictReader(rows):
            values = blocks[int(row["size"]), int(row["round"])][row["kind"]]
            for metric in ("p50", "p99"):
                self.assertAlmostEqual(values[metric] * 1000, float(row[metric + "_us"]))

    def test_invalid_latency(self):
        rows = (HERE / "trials.csv").read_text().splitlines()
        values = rows[1].split(",")
        values[rows[0].split(",").index("p50_us")] = "999999999"
        rows[1] = ",".join(values)
        with self.assertRaisesRegex(ValueError, "invalid measurement"):
            read(rows, candidate="adaptive")
