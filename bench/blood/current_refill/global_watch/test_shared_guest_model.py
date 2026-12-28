"""Check individual bounded FIFO transfers and the stalled packet control."""
import subprocess
import unittest

from . import model


class SharedGuest(unittest.TestCase):
    def test_vectors(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "SharedGuest.lean"],
            text=True, timeout=60).splitlines()
        expected = []
        for ready in range(1, 129):
            attempts = 4 * min(ready // 8, 4)
            expected.append(f"{ready} {attempts} {ready - 1 - attempts}")
        self.assertEqual(rows, expected)

    def test_interleavings(self):
        model.check("safe", module="SharedGuest")
        for mode, terms in (
            ("others", ("held = <<<<7>>, <<>>>>", "served = {4, 5, 6}")),
            ("bound", ("held = <<<<7, 6, 5, 4>>, <<>>>>", "served = {}")),
            ("drain", ("tried = <<4, 4>>", "served = {4, 5, 6, 7, 12, 13, 14, 15}")),
            ("mixed", ("refused = <<3, 0>>", "queue = <<7, 15, 6, 14>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="SharedGuest")

    def test_mutants(self):
        for mode, terms in (
            ("full", ("closed = FALSE", "served = {}", "refused = <<0, 1>>")),
            ("closed", ("closed = TRUE", "queue = <<>>", "refused = <<1, 0>>")),
            ("retry", ("tried = <<2, 0>>", "refused = <<1, 0>>")),
            ("copy", ("top = <<7, 15>>", "queue = <<7>>")),
            ("overflow", ("queue = <<7, 6, 5, 4, 15>>",)),
            ("back", ("fifo = FALSE",)),
            ("hoard", ('scenario = "single"', "held = <<<<7, 6, 5, 4>>, <<>>>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="SharedGuest")
