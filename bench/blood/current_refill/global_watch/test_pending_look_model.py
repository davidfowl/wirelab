"""One room's slow Look reservation, worker balance and delayed clears."""
import subprocess
import unittest

from . import model


class PendingLook(unittest.TestCase):
    def test_accounting(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "PendingLook.lean"],
            text=True, timeout=60).splitlines()
        expected = []
        for free in (0, 1, 2, 4):
            for pending in (0, 1):
                for result in range(5):
                    after = free - int(not pending and result in (0, 4))
                    bit = int(pending or result == 0)
                    expected.append(f"{free} {pending} {result} {after} {bit}")
        self.assertEqual(rows, expected)

    def test_schedules(self):
        model.check("safe", module="PendingLook")
        for mode, terms in (
            ("race", ('<<"send", "skip">>', "bit = TRUE")),
            ("drain", ('<<"owner", "skip">>', "free = 2")),
            ("wake", ('<<"woke", "queued">>', "free = 1")),
            ("failure", ('<<"full", "skip">>', "ordinary = TRUE")),
            ("shutdown", ('<<"closed", "skip">>', "closed = TRUE")),
            ("again", ('<<"done", "queued">>', "bit = TRUE", "free = 2")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="PendingLook")

    def test_mutants(self):
        for mode, terms in (
            ("double", ('<<"claim", "claim">>',)),
            ("charge", ('"skip"', "ordinary = TRUE", "free = 1")),
            ("foreign", ('"claim"', "bit = FALSE", "ordinary = FALSE")),
            ("early", ('"full"', "bit = FALSE")),
            ("full", ('"refunded"', "free = 1", "closed = FALSE")),
            ("closed", ('"refunded"', "free = 1", "closed = TRUE")),
            ("owner", ('"refunded"', "free = 2", "ordinary = FALSE")),
            ("extra", ('"woke"', "free = 3")),
            ("late", ('<<"done", "queued">>', "bit = FALSE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="PendingLook")
