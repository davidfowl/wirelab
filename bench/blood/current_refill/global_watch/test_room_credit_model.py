"""Test per-room reservation accounting, including both sides of the FIFO."""
from itertools import product
import subprocess
import unittest

from . import model


class RoomCredit(unittest.TestCase):
    def test_vectors(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "RoomCredit.lean"],
            text=True, timeout=60).splitlines()
        expected = [f"{a} {b} {c} {d} {16-a-b-c-d}"
                    for a, b, c, d in product(range(5), repeat=4)]
        self.assertEqual(rows, expected)

    def test_interleavings(self):
        model.check("safe", module="RoomCredit")
        for mode, terms in (
            ("last", ("q = <<2>>", 'phase = <<"ready", "send">>', "free = <<0, 0>>")),
            ("delay", ("held = 2", "q = <<>>", "free = <<0, 0>>")),
            ("reuse", ("visiting = 2", "q = <<1>>")),
            ("stop", ('phase = <<"stop", "ready">>', "top = <<1, 4>>")),
            ("drain", ("joined = TRUE", "held = 2")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="RoomCredit")

    def test_mutants(self):
        for mode, terms in (
            ("small", ('phase = <<"send", "send">>', "free = <<0, 0>>")),
            ("ignore", ("top = <<0, 4>>", "q = <<2>>")),
            ("drop", ("top = <<0, 4>>", "q = <<2>>")),
            ("early", ("free = <<1, 1>>", "q = <<2>>")),
            ("leak", ("closed = TRUE", "top = <<2, 4>>", "free = <<0, 1>>")),
            ("wrong", ("visiting = 2", "free = <<0, 1>>")),
            ("late", ("visiting = 2", "free = <<0, 1>>")),
            ("drainLeak", ("joined = TRUE", "done = {2}")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="RoomCredit")
