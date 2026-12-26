"""Exercise the acceptance checks against a complete saved round."""
from pathlib import Path
import unittest

from .report import read


class TrialChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = (Path(__file__).with_name("trials.csv")).read_text().splitlines()
        cls.first = [s for s in cls.lines if s.startswith(("round,", "1,"))]

    def test_complete(self):
        read(self.lines, 6)

    def test_incomplete_or_repeated_launch(self):
        for rows in (self.first[:-1], self.first + self.first[1:],
                     self.first[:17] + self.first[1:17] + self.first[33:]):
            with self.assertRaises(ValueError):
                read(rows, 1)

    def test_corrupt_sample(self):
        for key in ("completed", "gen2", "rss_kib", "cpu_ns", "requests"):
            lines = self.first.copy()
            fields = lines[-1].split(",")
            fields[lines[0].split(",").index(key)] = "0"
            lines[-1] = ",".join(fields)
            with self.subTest(key=key), self.assertRaises(ValueError):
                read(lines, 1)
