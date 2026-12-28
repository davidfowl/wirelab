"""Retain original release evidence and reject ambiguous or backdated marks."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import release_clock as clock


def edit(row, column, value):
    marks = list(row["marks"])
    i, = [i for i, mark in enumerate(marks) if int(mark.split()[4]) == row["ports"][-1]]
    fields = marks[i].split()
    fields[column] = str(value)
    marks[i] = " ".join(fields)
    return dict(row, marks=marks)


class ReleaseClock(unittest.TestCase):
    def test_replay(self):
        for reverse, name in ((False, "release"), (True, "release-reverse")):
            path = clock.HERE / (name + ".jsonl")
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp, "record.trace")
                self.assertEqual(clock.replay(path, reverse, trace), 1)
                self.assertEqual(trace.read_bytes(), path.with_suffix(".trace").read_bytes())
            for row in map(json.loads, path.read_text().splitlines()):
                vector, _ = clock.release(row)
                self.assertEqual(vector[0], 1 if row["prompt"] else 2)
                self.assertIs(row["passed"], row["prompt"])
                if not row["prompt"]:
                    self.assertGreaterEqual(row["verified"] - row["start"], 1_025_000_000)

    def test_controls(self):
        held, prompt, *_ = map(json.loads, (clock.HERE / "release.jsonl").read_text().splitlines())
        (_, begin, limit, sample, free), _ = clock.release(held)
        self.assertEqual(limit // clock.MS, (limit - 1) // clock.MS)
        for changed, reason in (
            (edit(held, 1, limit + 1), "drain deadline"),
            (edit(held, 2, 0), "observed branch"),
            (edit(held, 2, limit - 1), "early expiry"),
            (edit(held, 2, free + 1), "release clock"),
            (edit(held, 5, sample), "observed branch"),
            (edit(edit(held, 2, 0), 5, sample), "before client close"),
            (edit(held, 7, begin), "predecessor"),
            (edit(held, 4, held["ports"][0]), "port or path"),
            (edit(prompt, 5, 0), "observed branch"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                clock.release(changed)

    def test_judge(self):
        tool = os.environ.get("VIGIL", clock.MODEL.parents[2] / "vigil/bin/vigil")
        for name in ("release", "release-reverse"):
            trace = clock.HERE / (name + ".trace")
            result = subprocess.run([tool, "judge", clock.MODEL, trace, "--unit", "ms"],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("violates drain_admission (as recorded)"), 3)
        with TemporaryDirectory() as tmp:
            trace = Path(tmp, "invalid.trace")
            original = (clock.HERE / "release.trace").read_text()
            trace.write_text(original.replace("drain_due(1) 1026", "read_zero(1) 1026", 1))
            result = subprocess.run([tool, "judge", clock.MODEL, trace, "--unit", "ms"],
                                    capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("sampled_expiry", result.stdout + result.stderr)
