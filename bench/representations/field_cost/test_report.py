"""Replay the public data and check that broken matches are rejected."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from . import report


class MeasurementTests(unittest.TestCase):
    root = Path(__file__).parent

    def test_replay(self):
        with redirect_stdout(StringIO()):
            report.report(self.root)

    def test_ratio_is_paired(self):
        # Ratios of medians would say +50%, masking the two cheaper rounds.
        delta, wins = report.contrast([100, 200, 400], [80, 400, 300])
        self.assertAlmostEqual(delta, -20)
        self.assertEqual(wins, 2)

    def test_bad_pair(self):
        for key, value in (("build", "both"), ("signature", "changed"),
                           ("cpu_ns", "nan"), ("n", "0")):
            rows = report.read(self.root / "serial.csv")
            rows[0][key] = value
            with self.subTest(key=key), patch.object(report, "read", return_value=rows):
                with self.assertRaises(AssertionError), redirect_stdout(StringIO()):
                    report.timing(self.root, "serial")

    def test_storage_changed(self):
        rows = report.read(self.root / "meter.csv")
        rows[0]["cap_bytes_added"] = "1"
        with patch.object(report, "read", return_value=rows):
            with self.assertRaises(AssertionError), redirect_stdout(StringIO()):
                report.storage(self.root)
