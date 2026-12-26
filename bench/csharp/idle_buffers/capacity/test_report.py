import csv
import io
from pathlib import Path
import unittest

from .report import read


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = Path(__file__).with_name("trials.csv").read_text().splitlines()

    def test_all_orders(self):
        self.assertEqual(len(read(self.lines)), 12)

    def test_original_does_not_qualify_as_a_reuse_check(self):
        initial = Path(__file__).with_name("initial.csv").read_text().splitlines()
        with self.assertRaisesRegex(ValueError, "missing final sweep"):
            read(initial)
        self.assertEqual(len(read(initial, original=True)), 12)
        with self.assertRaisesRegex(ValueError, "original format"):
            read(self.lines, original=True)

    def test_missing_or_repeated(self):
        for rows in (self.lines[:-1], self.lines + self.lines[-1:]):
            with self.assertRaises(ValueError):
                read(rows)

    def test_corrupt_sample(self):
        for field, bad in (("new_connections", "1"), ("requests", "19999"),
                           ("final_sweep", "999"), ("p99_us", "nan"), ("cpu_ns", "0"), ("position", "2")):
            with self.subTest(field=field):
                lines = self.lines.copy()
                fields = lines[-1].split(",")
                fields[lines[0].split(",").index(field)] = bad
                lines[-1] = ",".join(fields)
                with self.assertRaises(ValueError):
                    read(lines)

    def test_repeated_order(self):
        rows = list(csv.DictReader(self.lines))
        for r in rows:
            r["position"] = str(("stock", "repeat", "grow").index(r["kind"])+1)
        out = io.StringIO()
        writer = csv.DictWriter(out, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "unbalanced"):
            read(out.getvalue().splitlines())
