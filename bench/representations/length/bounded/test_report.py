"""Guard the pairing, status checks and interpretation of the stored measurements."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from . import report

ROOT = Path(__file__).parent


class LengthTests(unittest.TestCase):
    def test_replay(self):
        with redirect_stdout(StringIO()):
            report.report(ROOT)

    def test_socket_controls(self):
        for field, value in (("order", "9"), ("cpu_ns", "nan"), ("p99_us", "0"),
                             ("signature", "changed"), ("n", "0")):
            rows = report.read(ROOT / "serial.csv")
            rows[0][field] = value
            with self.subTest(field=field), patch.object(report, "read", return_value=rows):
                with self.assertRaises(AssertionError), redirect_stdout(StringIO()):
                    report.timing(ROOT, "serial", {})

    def test_missing_repeat(self):
        rows = report.read(ROOT / "heads.csv")
        rows[-1] = rows[0]
        with self.assertRaises(AssertionError), patch.object(report, "read", return_value=rows):
            report.timing(ROOT, "heads", {})

    def test_rejection_allocates(self):
        rows = report.read(ROOT / "alloc.csv")
        for row in rows:
            if row["build"] == "trial" and row["case"] == "over":
                row["bytes"] = "296"
                row["allocations"] = "2"
        with self.assertRaises(AssertionError), patch.object(report, "read", return_value=rows):
            with redirect_stdout(StringIO()):
                report.allocations(ROOT)
