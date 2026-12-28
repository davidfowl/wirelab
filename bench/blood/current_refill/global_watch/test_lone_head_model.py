"""Lone continuation decision and the independent watchdog path."""
from itertools import product
import subprocess
import unittest

from . import model


class LoneHead(unittest.TestCase):
    def test_vectors(self):
        bits = (0, 1)
        rows = list(product((0, 1, 2), bits, (0, 40), (0, 9), bits, bits, bits,
                            (49999, 50000, 50001), bits))
        answers = []
        for reports, left, used, head, large, closing, pending, cost, free in rows:
            if cost <= 50000 or not free:
                answers.append("none")
            elif reports != 1 or left or not used or not head or large or closing or pending:
                answers.append("send")
            else:
                answers.append("skip")
        got = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", model.HERE / "LoneHead.lean",
             *(",".join(map(str, row)) for row in rows)], text=True, timeout=60)
        self.assertEqual(got.splitlines(), answers)

    def test_watch(self):
        model.check("safe", module="LoneHead")
        for mode, terms in (
            ("delayed", ('event = "ready"', "busy = TRUE", "now = 4", "since = 1")),
            ("help", ('owner = "helper"', 'event = "handled"', "busy = TRUE")),
            ("alone", ('owner = "guard"', 'peer = "other"', "busy = TRUE")),
            ("own", ('owner = "local"', "now = 1")),
            ("race", ('owner = "local"', 'peer = "awake"')),
            ("zero", ('owner = "aside"', "since = 0")),
            ("debit", ('peer = "waiting"', "free = 0")),
            ("early", ("offered = 1",)),
            ("disable", ("now = 2", "since = 1")),
            ("abandon", ('owner = "local"', "busy = TRUE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="LoneHead")
