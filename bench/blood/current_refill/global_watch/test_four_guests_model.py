"""One contended receiver and exact four-guest stack restoration."""
import subprocess
import unittest

from . import model


class FourGuests(unittest.TestCase):
    def test_budget(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "FourGuests.lean"],
            text=True, timeout=60).splitlines()
        expected = []
        for ready in range(1, 129):
            count = min(ready // 8, 4)
            expected.append(f"{ready} {count} {ready - 1 - 4 * count}")
        self.assertEqual(rows, expected)

    def test_interleavings(self):
        model.check("safe", module="FourGuests")
        for mode, terms in (
            ("retry", ("closed = FALSE", "<<27, 26, 25, 24>>", "<<15, 14, 13, 12>>")),
            ("race", ("first = 15", "count = 1", "<<27, 26, 25, 24>>")),
            ("eight", ("count = 8", "held = <<>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="FourGuests")

    def test_mutants(self):
        for mode, terms in (
            ("full", ("closed = FALSE", "size = 15", "served = {}")),
            ("closed", ("closed = TRUE", "<<12, 13, 14, 15,")),
            ("short", ("size = 2", "<<1, 2>>")),
            ("copy", ("size = 15", "served = {}")),
            ("wrong", ("count = 1", "served = {12}")),
            ("early", ("count = 1", "held = <<15, 14, 13, 12>>")),
            ("extra", ("count = 9",)),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="FourGuests")
