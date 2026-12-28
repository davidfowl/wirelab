"""Bound table scratch reuse between two nonblocking close sweeps."""
from pathlib import Path
import subprocess
import unittest

from .. import spacing
from . import model


class DrainScratch(unittest.TestCase):
    def test_pinned_limits(self):
        spec = Path(__file__).with_name("DrainScratch.tla").read_text()
        for unit, name, constant, limit in (
                ("room", "SWEEP_READS", "Quota", 16),
                ("limits", "IO_BLOCK_BYTES", "Block", 8192)):
            source = subprocess.check_output(
                ["git", "show", f"{spacing.BASE}:src/blood/{unit}.blood"], cwd=spacing.ROOT, text=True)
            self.assertIn(f"priv const {name}: u64 = {limit}", source.splitlines())
            self.assertIn(f"{constant} == {limit}", spec.splitlines())

    def test_schedules(self):
        model.check("safe", module="DrainScratch")
        for mode, terms in (
            ("reuse", ('pc = <<"again", "park">>', "waited = 2", "capacity = 8192", "length = 0")),
            ("reverse", ('pc = <<"vacate", "again">>', "waited = 1", 'result = "EOF"')),
            ("last", ("reads = 16", 'result = "error"', '"vacate"', "owner = 0")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="DrainScratch")

    def test_controls(self):
        for mode, terms in (
            ("outside", ('"clear"', '"recv"', "waited = ")),
            ("dirty", ('"decide"', 'result = "data"', "length = 1")),
            ("retain", ('"decide"', "capacity = 8193", "length = 0")),
            ("early", ('result = "WouldBlock"', '"vacate"', "mismatch = TRUE")),
            ("lost", ("reads = 16", '"park"', 'result = "data"', "mismatch = TRUE")),
            ("overread", ("reads = 16", '"recv"', "mismatch = TRUE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="DrainScratch")
