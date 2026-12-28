"""Distinguish the observed release path from elapsed time alone."""
import subprocess
import unittest

from . import model


def lean(*rows):
    return subprocess.run(
        ["lean", "-DwarningAsError=true", "--run", model.HERE / "ReleaseClock.lean",
         *(",".join(map(str, row)) for row in rows)],
        capture_output=True, text=True, timeout=30)


class ReleaseClock(unittest.TestCase):
    def test_marks(self):
        start = 987654321
        end = start + 100_000_000
        rows = [(k, start, end, t, end+1) for t in (end, end+1) for k in (1, 2)]
        result = lean((1, start, end, start, end), *rows)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["eof", "eof", "timer", "eof", "timer"])
        for bad in ((0, start, end, end, end), (3, start, end, end, end),
                    (1, 0, 100_000_000, 1, 2), (1, start, end-1, start, end),
                    (1, start, end, start-1, end), (1, start, end, end, end-1),
                    (2, start, end, end-1, end+1)):
            with self.subTest(row=bad):
                rejected = lean(rows[0], bad)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn("missing or invalid release evidence", rejected.stderr)
                self.assertFalse(rejected.stdout)

    def test_orders(self):
        model.check("safe", module="ReleaseClock")
        clocks = ("returned = 1", "fin = 1", "decision = 3", "freed = 3")
        for mode, terms in (
            ("sweep", (*clocks, "mark = 1")),
            ("expiry", (*clocks, "mark = 2")),
            ("unmarked", ('cause = "error"', "freed = 3", "mark = 0")),
            ("early", ('cause = "timer"', "decision = 1")),
            ("late", ('cause = "eof"', "mark = 2")),
            ("client", ('cause = "timer"', "returned = 1", "mark = 1")),
            ("missing", ('cause = "error"', "mark = 2")),
            ("error", ('cause = "error"', "mark = 1")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ReleaseClock")
