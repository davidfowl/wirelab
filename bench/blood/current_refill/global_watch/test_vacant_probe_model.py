"""Probe only at a guarded transition from crowded to vacant."""
from itertools import product
import subprocess
import unittest

from . import model


class VacantProbe(unittest.TestCase):
    def test_vectors(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "VacantProbe.lean"],
            text=True, timeout=60).splitlines()
        bits = (0, 1)
        inputs = product(bits, bits, bits, bits, bits, (999999, 1000000, 1000001),
                         (1000000,), bits, bits)
        expected = []
        for row in inputs:
            was, full, handed, retiring, stopping, rearm, now, paid, ahead = row
            veto = not was or full or handed or retiring or stopping or rearm > now or (ahead and not paid)
            expected.append(" ".join(map(str, (*row, int(not veto)))))
        self.assertEqual(rows, expected)

    def test_orders(self):
        model.check("safe", module="VacantProbe")
        for mode, terms in (
            ("success", ('poll = "off"', 'outcome = "won"', "deadline = 17", "now = 12")),
            ("more", ('poll = "listen"', "left = 2", "attempts = 1")),
            ("retry", ('outcome = "error"', 'poll = "timer"')),
            ("veto", ('outcome = "reserved"', 'poll = "listen"')),
            ("fallback", ('outcome = "empty"', 'poll = "listen"')),
            ("late", ('wake = "sticky"', 'poll = "off"', "full = TRUE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="VacantProbe")

    def test_faults(self):
        for mode, terms in (
            ("ahead", ('gate = "ahead"', "attempts = 1")),
            ("delay", ('gate = "delay"', "attempts = 1")),
            ("bypass", ('outcome = "reserved"', 'phase = "refresh"')),
            ("batch", ("attempts = 2",)),
            ("deadline", ('outcome = "won"', "deadline = 50")),
            ("clock", ('outcome = "won"', "now = 10", "deadline = 17")),
            ("old", ('outcome = "won"', "crowded = FALSE")),
            ("lost", ('outcome = "empty"', 'poll = "off"')),
            ("silent", ('poll = "off"', "left = 1", 'wake = "none"')),
            ("forget", ('poll = "off"', 'wake = "none"', "left = 1")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="VacantProbe")
