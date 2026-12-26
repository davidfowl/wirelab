"""Prevent cross-experiment comparisons and missing socket checks."""
from pathlib import Path
import unittest

from ..capacity.report import read
from .report import read as burst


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


class BurstTrials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = Path(__file__).with_name("burst.csv").read_text().splitlines()

    def test_complete(self):
        self.assertEqual(len(burst(self.lines)), 6)
        for partial in (self.lines[:-1], self.lines + self.lines[-1:]):
            with self.assertRaises(ValueError):
                burst(partial)

    def test_reject_clock_and_counter_mutations(self):
        for key, bad in (("requests", "999"), ("final_sweep", "999"), ("round", "8"),
                         ("after_hwm", "1"), ("finish_max", "999999999"),
                         ("lag99", "999999999"), ("lag99", "1"), ("finish99", "1"), ("position", "2")):
            lines = self.lines.copy()
            values = lines[1].split(",")
            values[lines[0].split(",").index(key)] = bad
            lines[1] = ",".join(values)
            with self.subTest(key=key), self.assertRaises(ValueError):
                burst(lines)
