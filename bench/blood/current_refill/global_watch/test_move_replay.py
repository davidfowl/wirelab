"""Require the two original losses per width and both native repair orders."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import full, move_replay as check, skew, vacancy_gate

HERE = check.HERE
STORE = "3ba4f706246c8b91fe813ca45324d445c83cac9e32c508c72076792afe2d4013"


def rows(name):
    return [json.loads(line) for line in (HERE / (name + ".jsonl")).read_text().splitlines()]


class ReleaseMove(unittest.TestCase):
    def test_orders(self):
        for name, reverse in (("move", False), ("move-reverse", True)):
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                path = Path(tmp) / "observed.trace"
                self.assertEqual(check.replay(HERE / (name + ".jsonl"), reverse, path), 1)
                self.assertEqual(path.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                cases = rows(name)
                outcomes = check.check_elections(cases)
                self.assertEqual((outcomes.count("protected"), outcomes.count("eligible")), (6, 3))
                for r, case in zip(cases, check.capture.order(reverse), strict=True):
                    lost, waits = check.assess(r, case)
                    self.assertLess(max(waits), check.LIMIT)
                    self.assertEqual(lost, r["arm"].startswith("old") and bool(r["delay"]))
                    if lost:
                        self.assertLess(r["received"], r["target_ns"])
                        self.assertEqual(r["reuse_error"], "AssertionError")
                        self.assertLessEqual(r["reuse_failed_ns"], r["end"])

    def test_controls(self):
        cases = rows("move")
        order = check.capture.order(False)
        for i, edits, reason in (
            (0, dict(ports=cases[0]["ports"][:-1]), "ten connections"),
            (1, dict(closing=cases[1]["idle"]), "handover gap"),
            (2, dict(announced=False), "announced return"),
            (3, dict(checks=cases[3]["checks"][:-1]), "wave order"),
            (0, dict(reuse_send_ns=cases[0]["target_ns"] - 1), "scheduled return"),
            (2, dict(sha256=cases[0]["sha256"]), "case"),
        ):
            with self.subTest(i=i, reason=reason), self.assertRaisesRegex(ValueError, reason):
                check.assess(dict(cases[i], **edits), order[i])
        row = cases[7]
        notice, confirm = [list(map(int, line.split())) for line in row["marks"]]
        for i, column, new, reason in (
            (1, 4, confirm[4] + 1, "changed election"),
            (1, 1, notice[1] + 50 * check.MS - 1, "confirmation"),
            (0, 1, notice[3] + 925 * check.MS - 1, "release"),
        ):
            marks = [notice.copy(), confirm.copy()]
            marks[i][column] = new
            edited = dict(row, marks=[" ".join(map(str, line)) for line in marks])
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                check.assess(edited, order[7])

    def test_judge(self):
        tool = os.environ.get("VIGIL", check.MODEL.parents[2] / "vigil/bin/vigil")
        for name in ("move", "move-reverse"):
            result = subprocess.run([tool, "judge", check.MODEL, HERE / (name + ".trace"), "--unit", "ms"],
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("violates keep_return (as recorded)"), 6)

    def test_other_gates(self):
        pin = vacancy_gate.RELEASE_MOVE
        self.assertEqual(pin, check.capture.PINS["new"])
        path = HERE / "move-split.jsonl.gz"
        with redirect_stdout(StringIO()):
            with (HERE / "move-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "move-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)
            self.assertEqual(vacancy_gate.dispatch.replay(path, False, vacancy_gate.public.pins(pin)), 1)
        with gzip.open(path) as stream:
            cases = list(map(json.loads, stream))
        self.assertEqual([sum(r["passed"] for r in group) for group in (cases[:6], cases[6:])], [4, 6])
