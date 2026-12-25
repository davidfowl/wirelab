"""Controls for the launch order, clock conversion and split regression screen."""
from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
import unittest

from .report import compare, samples
from .run import schedule


class TimingChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with Path(__file__).with_name("runs.csv").open(newline="") as source:
            cls.rows = list(csv.DictReader(source))

    def test_balance(self):
        launches = list(schedule())
        for mode in ("default", "disabled"):
            builds = [build for _, m, build in launches if m == mode]
            self.assertEqual(builds, ["scalar", "span", "span", "scalar"] * 4)

    def test_control_is_separate(self):
        with Path(__file__).with_name("control.csv").open(newline="") as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(len(samples(rows, control=True)), 16)
        with self.assertRaises(ValueError):
            samples(rows)

    def test_reject_gaps_reordering_and_invalid_clock(self):
        rows = self.rows
        for broken in (rows[:-1], [rows[1], rows[0], *rows[2:]],
                       [dict(rows[0], ns1="nan"), *rows[1:]],
                       [dict(rows[0], hz="0"), *rows[1:]]):
            with self.assertRaises(ValueError):
                samples(broken)

    def test_screen_requires_seven_joint_losses_and_both_thresholds(self):
        # One tick at 100 Hz is 10 ms. Six equal batches of 32,768 requests
        # at 1 microsecond per request take 196.608 ms together.
        rows = [dict(row, cpu_ticks="20", hz="100",
                     **{f"ns{i}": "32768000" for i in range(1, 7)}) for row in self.rows]
        data = samples(rows)
        scalar = data[1, "default", "scalar", "split"]
        self.assertAlmostEqual(scalar[0], 200_000 / 196_608)
        self.assertEqual(scalar[1], 1.0)
        for count, factor, expected in [(6, 1.2, False), (7, 1.01, False), (7, 1.2, True)]:
            for i in range(1, count + 1):
                data[i, "default", "span", "split"] = scalar[0] * 1.2, scalar[1] * factor
            with redirect_stdout(StringIO()):
                self.assertEqual(compare(data, "default", "split"), (count, expected))


if __name__ == "__main__":
    unittest.main()
