"""Replay socket checks, including every missed deadline, without traffic."""
import json
from pathlib import Path
import subprocess
import unittest

from . import eighth

HERE = Path(__file__).parent
LEAN = ["lean", "-DwarningAsError=true", "--run", HERE / "Eighth.lean"]


def load(drain=False, reverse=False):
    stem = ("teardown" if drain else "eighth") + ("_reverse" if reverse else "")
    return [json.loads(s) for s in (HERE / (stem + ".jsonl")).read_text().splitlines()]


class Eighth(unittest.TestCase):
    def test_captures(self):
        cases, verdicts = [], []
        for drain in (False, True):
            for reverse in (False, True):
                rows = load(drain, reverse)
                self.assertEqual(eighth.review(rows, reverse, drain), 1)
                for r in rows:
                    self.assertEqual(r["passed"], r["prompt"] if drain else not r["prefix"])
                    start = r["start"]
                    minimum = eighth.NEAR if drain else eighth.HOLD
                    suffix = r.get("suffix", start) - start
                    elapsed = r["verified"] - start
                    cases.append(f'{int(r["prefix"])},{minimum},{suffix},{elapsed}')
                    verdicts.append(str(r["passed"]).lower())
        cases += ["0,1050000000,0,999999999", "0,1050000000,0,1000000000"]
        actual = subprocess.check_output(LEAN + cases, text=True)
        self.assertEqual(actual.splitlines(), verdicts + ["true", "false"])

    def test_impossible(self):
        result = subprocess.run(LEAN + ["1,925000000,925000000,924999999"],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("early service", result.stderr)

    def test_controls(self):
        base = load()
        held, silent = base[1], base[0]
        for i, change in (
            (0, dict(verified=silent["start"] + eighth.SECOND, eof=silent["start"] + eighth.SECOND)),
            (1, dict(suffix=held["start"] + eighth.HOLD - 1)),
            (1, dict(early_verified=held["sent"])),
            (1, dict(passed=True)),
            (1, dict(announced=False)),
            (1, dict(reused=7)),
            (1, dict(sha256=silent["sha256"][1:])),
            (1, dict(failure="EOF")),
        ):
            rows = load()
            rows[i].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                eighth.review(rows, False, False)
        for i, change in ((1, dict(closed=0)), (0, dict(closed=1)), (1, dict(prompt=False))):
            rows = load(drain=True)
            rows[i].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                eighth.review(rows, False, True)
        with self.assertRaises(ValueError):
            eighth.review(base[:-1], False, False)
