"""Prevent cross-experiment comparisons and missing socket checks."""
from pathlib import Path
import unittest

from ..capacity.report import read


class InputTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = Path(__file__).with_name("trials.csv").read_text().splitlines()

    def test_all_orders_and_both_sizes(self):
        self.assertEqual(len(read(self.lines, candidate="wait")), 12)

    def test_writer_cannot_substitute(self):
        with self.assertRaises(ValueError):
            read(self.lines)
        with self.assertRaises(ValueError):
            read([line.replace(",wait,", ",grow,", 1) for line in self.lines], candidate="wait")

    def test_keep_original_connections(self):
        with self.assertRaises(ValueError):
            read(self.lines, original=True, candidate="wait")
        for key, bad in (("new_connections", "1"), ("final_sweep", "999")):
            lines = self.lines.copy()
            values = lines[1].split(",")
            values[lines[0].split(",").index(key)] = bad
            lines[1] = ",".join(values)
            with self.subTest(key=key), self.assertRaises(ValueError):
                read(lines, candidate="wait")
