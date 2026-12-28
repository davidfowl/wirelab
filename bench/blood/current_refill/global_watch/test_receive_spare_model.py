"""Receive storage is local to a worker. Parked bytes follow their guest."""
import subprocess
import unittest

from . import model


class ReceiveSpare(unittest.TestCase):
    def test_vectors(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "ReceiveSpare.lean"],
            text=True, timeout=60).splitlines()
        expected = []
        for n in (0, 1, 511, 512, 513, 8192, 16383, 16384, 16385):
            for upload in (0, 1):
                copy = int(not upload and n <= 512)
                expected.append(f"{n} {upload} {copy} {n if n <= 16384 else 0}")
        self.assertEqual(rows, expected)

    def test_orders(self):
        model.check("safe", module="ReceiveSpare")
        for mode, terms in (
            ("migrate", ('phase = "resumed"', 'other = "error"', "upload = TRUE", "<<1, 2>>")),
            ("overlap", ('phase = "resumed"', 'other = "busy"', "<<4, 5>>", "<<9>>")),
            ("keep", ("retained = <<16384, 16384>>",)),
            ("drop", ("peak = 16385", "retained = <<0, 0>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ReceiveSpare")

    def test_mutants(self):
        for mode, terms in (
            ("uploadCopy", ('phase = "resumed"', "upload = TRUE", "savedCap = 512")),
            ("length", ('phase = "active"', "savedCap = 513")),
            ("duplicate", ('phase = "active"', "cap = 512")),
            ("body", ("upload = TRUE", "<<1, 2, 3>>")),
            ("old", ('phase = "parked"', "<<3")),
            ("alias", ('phase = "parked"', "ptr = <<1, 2, 1>>")),
            ("borrow", ('phase = "resumed"', 'other = "busy"', "<<9>>")),
            ("dirty", ('phase = "parked"', "<<4, 5>>")),
            ("error", ('other = "error"', "<<9>>")),
            ("large", ("peak = 16385", "retained = <<16385, 0>>")),
            ("empty", ('phase = "normal"', "savedCap = 512")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ReceiveSpare")
