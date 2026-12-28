"""Check clockwise relay with a private one-entry inbox per helper."""
from pathlib import Path
import subprocess
import unittest

from . import model


class RelayRoute(unittest.TestCase):
    def test_successors(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("RelayRoute.lean")],
            text=True).splitlines()
        self.assertEqual(rows, ["0 1", "1 2", "2 3", "3 0"])

    def test_inboxes(self):
        model.check("safe", module="RelayRoute")
        for mode, terms in (
            # Reachability. Full and closed destinations still leave a visit due.
            ("all", ("path = <<3, 0, 1, 2>>",)),
            ("packed", ("donors = {}", "popped = 0")),
            ("full", ('refusal = "full"', "popped = 1", "served = 0")),
            ("closed", ('refusal = "closed"', "popped = 1", "served = 0")),
            # Controlled changes. Require the actual failing state.
            ("wrong", ("path = <<3>>", "<<0, 3>>")),
            ("self", ("path = <<3>>", "3 :> <<<<3, 3>>>>")),
            ("wrap", ("path = <<3>>", "1 :> <<<<3, 3>>>>")),
            ("steal", ("path = <<2>>",)),
            ("overfill", ("path = <<3>>", "<<0, 1>>", "<<3, 3>>")),
            ("lose", ("popped = 1", "served = 0", "path = <<3>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="RelayRoute")
