"""The RSS slope is meaningless if some of the counted peers went away."""
import contextlib
import csv
import io
from pathlib import Path
import unittest

from bench.connection_ceiling.rattle.run import report


class Coverage(unittest.TestCase):
    def setUp(self):
        with Path(__file__).with_name("results.csv").open(newline="") as stream:
            self.rows = list(csv.DictReader(stream))

    def test_record(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report(self.rows)

    def test_early_close(self):
        next(r for r in self.rows if r["connections"] == "512")["reused"] = "511"
        with self.assertRaisesRegex(ValueError, "incomplete reuse"):
            report(self.rows)

    def test_missing_writer(self):
        next(r for r in self.rows if r["state"] == "full")["completed"] = "0"
        with self.assertRaisesRegex(ValueError, "incomplete hold"):
            report(self.rows)

    def test_duplicate_in_place_of_larger_sample(self):
        self.rows[1] = self.rows[0]
        with self.assertRaisesRegex(ValueError, "wrong case order"):
            report(self.rows)

    def test_mixed_pools(self):
        next(r for r in self.rows if r["state"] == "head")["workers"] = "34"
        with self.assertRaisesRegex(ValueError, "worker count"):
            report(self.rows)
