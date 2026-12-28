"""Tag one slow Look and distinguish reception from watch acquisition."""
import subprocess
import unittest

from . import model


def lean(*rows):
    return subprocess.run(
        ["lean", "-DwarningAsError=true", "--run", model.HERE / "LookTurn.lean", *rows],
        capture_output=True, text=True, timeout=30)


class LookTurn(unittest.TestCase):
    def test_turns(self):
        last = 2**64 - 1
        result = lean("1,0", "1,1", "1,3", f"{last-1},{last}", f"{last},{last}")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["none", "same", "newer", "newer", "same"])
        for row, reason in (("0,0", "zero tag"), ("3,2", "older publication"),
                            (f"1,{last+1}", "outside u64")):
            with self.subTest(row=row):
                rejected = lean("1,1", row)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn(reason, rejected.stderr)
                self.assertFalse(rejected.stdout)

    def test_schedules(self):
        model.check("safe", module="LookTurn")
        for mode, terms in (
            ("same", ('result = "same"', "observed = 2", "holder = 3")),
            ("held", ('result = "none"', "observed = 0", "holder = 1")),
            ("owner", ('result = "drained"', "received = 0")),
            ("before", ('result = "newer"', "sent = 3", "tag = 2")),
            ("after", ('result = "newer"', "received = 2", "observed = 3")),
            ("skip", ("n = 3", "turn = 2")),
            ("retag", ("sent = 3", "tag = 3")),
            ("credit", ('result = "same"', "received = 0")),
            ("phantom", ('result = "same"', "holder = 1", "observed = 2")),
            ("stale", ('result = "same"', "observed = 3", "tag = 2")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="LookTurn")
