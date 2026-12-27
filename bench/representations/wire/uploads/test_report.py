from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest

from . import alternate
from .report import read, report

HERE = Path(__file__).resolve().parent


class UploadTests(unittest.TestCase):
    def test_schedule(self):
        with redirect_stdout(StringIO()):
            report(read(HERE / "inline.csv"))
            alternate.report(HERE / "alternate.csv", alternate.CASES, alternate.ORDERS * 4)
        subprocess.run([sys.executable, "-B", "-m", __package__ + ".socket_run", HERE / "serial.csv",
                        "--report", "--rounds", "32"], check=True, stdout=subprocess.PIPE)

    def test_corrupt_inline(self):
        rows = read(HERE / "inline.csv")
        with self.assertRaises(ValueError), redirect_stdout(StringIO()):
            report(rows[:-1])
        for key, value in (("allocated_bytes", "0"), ("cpu_ns", "0"), ("build", "changed"),
                           ("case", "changed"), ("order", "9"), ("n", "1")):
            with self.subTest(field=key), self.assertRaises(ValueError), redirect_stdout(StringIO()):
                report([dict(rows[0], **{key: value}), *rows[1:]])
