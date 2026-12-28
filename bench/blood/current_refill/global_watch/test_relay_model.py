"""Bound one publication, including delayed hints and rejected sends."""
from itertools import product
from pathlib import Path
import subprocess
import unittest

from . import model


class Relay(unittest.TestCase):
    def test_budget(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Relay.lean")],
            text=True).splitlines()
        for row, (budget, remaining) in zip(rows, product(range(5), range(34)), strict=True):
            expected = min(max(0, budget - 1), remaining // 8)
            self.assertEqual(row, f"{budget} {remaining} {expected}")

    def test_lineage(self):
        model.check("safe", module="Relay")
        model.check("witness", "held = <<15, 46>>", "fresh = TRUE", "sent = 2", module="Relay")
        for mode, terms in (
            ("reset", ("fresh = TRUE", "sent = 2", "queued = 3")),
            ("empty", ("held = <<0, 0>>", "invalid = TRUE", "left = 0")),
            ("repeat", ("turns = <<2, 0>>", "invalid = TRUE")),
            ("copy", ("left = 15", "held = <<15, 0>>")),
            ("lose", ("left = 14", "held = <<0, 0>>", "sent = 1")),
            ("wrong", ("part = 0", "sent = 2")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="Relay")
