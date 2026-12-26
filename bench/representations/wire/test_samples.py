"""Replay only the observations in this study. No absolute CPU thresholds."""
from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
import unittest

from .fields import run as fields
from .framing.report import check
from .reader import run as reader
from .writer import report as writer

ROOT = Path(__file__).resolve().parent


class Observations(unittest.TestCase):
    def test_reader(self):
        with redirect_stdout(StringIO()):
            reader.report(ROOT / "reader/samples.csv")

    def test_writer(self):
        with redirect_stdout(StringIO()):
            writer.report(ROOT / "writer/results.csv")

    def test_fields(self):
        with redirect_stdout(StringIO()):
            fields.report()

    def test_framing(self):
        for series in ("first", "repeat"):
            with (ROOT / "framing" / (series + ".csv")).open() as f:
                rows = list(csv.DictReader(f))
            observations = list(check(rows))
            self.assertEqual(len(observations), 21)
            root = {method: size for case, method, _, size, *_ in observations if case == "root"}
            self.assertEqual(root, {"OriginalLine": 24, "LiteralLine": 0})
            for changed in [rows[:-1], rows + rows[:1], [dict(rows[0], checksum="99"), *rows[1:]]]:
                with self.assertRaises(ValueError):
                    list(check(changed))
