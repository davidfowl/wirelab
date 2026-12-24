import contextlib
import csv
import io
from pathlib import Path
import unittest

from bench.paired.tail import main, read_pairs, summarize, table


def recorded(name):
    with (Path(__file__).parent / "reader" / name).open() as source:
        return list(csv.DictReader(source))


class TailReport(unittest.TestCase):
    def test_pair_sign_and_cpu_units(self):
        warmup, requests, groups = read_pairs(recorded("revisions.csv"))
        self.assertEqual((warmup, requests), (1024, 4096))
        pairs = groups[1, 3]
        self.assertEqual([p.first for p in pairs], ["before", "after", "before", "after"])
        self.assertEqual(pairs[0].delta_ns, 435205 - 578582)
        self.assertEqual(pairs[1].delta_ns, 384238 - 313583)
        self.assertAlmostEqual(pairs[1].percent, 100 * (384238 / 313583 - 1))
        self.assertAlmostEqual(pairs[1].cpu_us, (294528399 - 315673901) / (4096 * 1000))

    def test_median_of_paired_changes(self):
        _, _, groups = read_pairs(recorded("repeat.csv"))
        # The difference of the two p99 medians has the opposite sign here.
        self.assertEqual(summarize(groups[4, 3]),
                         "1341.7 → 1073.5 | +44.0 | +2.7% | 306.7 | 2/6 | -8.84 | 5/6")

    def test_order_and_observations(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            table("revisions", read_pairs(recorded("revisions.csv")), show_pairs=True)
        text = output.getvalue()
        self.assertIn("| 1 | 3 | before | 487.8 → 440.9 | -46.9 | -6.1% | 96.5 | 1/2 | +21.46 | 0/2 |", text)
        self.assertIn("| 1 | 3 | after | 417.8 → 469.4 | +51.5 | +14.4% | 51.5 | 0/2 | +7.33 | 1/2 |", text)
        self.assertIn("| 1 | 3 | 2 | after | 313.6 → 384.2 | +70.7 | +22.5% | -5.16 |", text)

    def test_invalid_inputs(self):
        rows = recorded("repeat.csv")
        for bad in (recorded("kestrel.csv"), [], rows[1:], rows + rows, [rows[1], rows[0], *rows[2:]],
                    [dict(rows[0], p99_ns="0"), *rows[1:]], [dict(rows[0], requests="256"), *rows[1:]]):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                read_pairs(bad)

    def test_control_kept_separate(self):
        # Exercise the optional input using two recorded files of different sizes.
        # The CLI cannot infer executable identity from the samples.
        root = Path(__file__).parent / "reader"
        with contextlib.redirect_stdout(io.StringIO()) as output:
            main([str(root / "repeat.csv"), "--control", str(root / "revisions.csv")])
        text = output.getvalue()
        self.assertIn("Verify build identity separately", text)
        self.assertIn("request counts differ", text)
        first, second = text.split("### A/A control")
        self.assertIn("8,192 measured GETs", first)
        self.assertIn("4,096 measured GETs", second)


if __name__ == "__main__":
    unittest.main()
