"""Release protection applies to a peer idling during the matching drain."""
import subprocess
import unittest

from . import model


class ReleaseMove(unittest.TestCase):
    def test_lean(self):
        subprocess.run(["lean", "-DwarningAsError=true", model.HERE / "ReleaseMove.lean"],
                       check=True, timeout=30)

    def test_interleavings(self):
        model.check("safe", module="ReleaseMove")
        for mode, terms in (
            ("young", ("moved = 1300", 'result = "wait"', "age = 150")),
            ("superseded", ("claim = 3", "released = 0")),
            ("edge", ("age = 925", 'result = "notice"')),
            ("floor", ("age = 975", 'result = "ageOK"')),
            ("overlap", ("snap = 0", 'result = "retry"')),
            ("returned", ('peer = "busy"', 'result = "absent"')),
            ("foreign", ("claim = 0", "replaced = TRUE")),
            ("older", ("prior = 1400", "released = 1300")),
            ("blind", ("moved = 0",)),
            ("offer", ("moved = 1000", "released = 1300", 'result = "uncovered"')),
            ("stale", ("snap = 0", "epoch = 1")),
            ("strict", ("age = 925", 'result = "wait"')),
            ("grace", ("age = 925", 'result = "ageOK"')),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ReleaseMove")
