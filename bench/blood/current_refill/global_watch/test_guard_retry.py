"""Retain failed setups and judge the timestamps of the actual native two-visit path."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import retry_peer as peer
from .test_lone_head import judge

HERE = Path(__file__).parent


def data(force, reverse):
    path = HERE / ("guard-retry" + ("-forced" if force else "") + ("-reverse" if reverse else "") + ".jsonl")
    return path, list(map(json.loads, path.read_text().splitlines()))


class GuardRetry(unittest.TestCase):
    def test_replay(self):
        for forced in (False, True):
            for reverse in (False, True):
                pins = peer.plan(forced, reverse)
                path, rows = data(forced, reverse)
                with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                    trace = Path(tmp, "holds.trace")
                    self.assertEqual(peer.replay(path, pins, trace), int(not forced))
                    if forced:
                        result = judge(trace, "ns")
                        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                        self.assertEqual(result.stdout.count("violates independent_reply (as recorded)"), 2)
                    else:
                        self.assertFalse(trace.exists())
                        failed = [r["mode"] for r in rows if "failure" in r]
                        self.assertEqual(failed, ["quiet-late", "fixed"] if reverse else ["quiet"])

    def test_clocks(self):
        cases = [(1, 1000001, 2000001), (0, 1000001, 2000001),
                 (1, 1000000, 2000001), (1, 1000001, 2000000)]
        for force in (False, True):
            for reverse in (False, True):
                for name, row in zip(peer.plan(force, reverse), data(force, reverse)[1], strict=True):
                    pin = peer.plan(force, reverse)[name]
                    self.assertEqual((row["mode"], row["sha256"]), (name, pin))
                    if "failure" in row:
                        self.assertEqual(row["failure"], "ValueError('no hold')")
                        self.assertNotIn("send", row)
                        continue
                    times, _ = peer.check(row, name, pin)
                    if times:
                        cases.append(times)
        self.assertEqual(len(cases), 10)
        output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                          HERE / "GuardRetry.lean", *[",".join(map(str, c)) for c in cases]],
                                         text=True)
        self.assertEqual(list(map(int, output.splitlines())), [1, 0, 0, 0] + [1] * 6)

    def test_controls(self):
        row = data(True, False)[1][0]
        name = "fixed"
        pin = peer.FORCED[name]
        peer.check(row, name, pin)
        retry, = [m for m in row["marks"] if m.startswith("retry ")]
        _, stamp, seen, at, returned = retry.split()
        resume, = [int(m.split()[1]) for m in row["marks"] if m.startswith("resume ")]
        for key, value in (
            ("sha256", peer.NATURAL[name]),
            ("verified", resume),
            ("marks", [m for m in row["marks"] if not m.startswith("look ")]),
            ("marks", [m for m in row["marks"] if not m.startswith(f"got {returned} ")]),
            ("marks", [m for m in row["marks"] if m != retry]),
            ("marks", row["marks"] + [retry]),
            ("marks", [m.replace(retry, f"retry {stamp} {stamp} {at} {returned}") for m in row["marks"]]),
            ("marks", [m.replace(retry, f"retry {stamp} {seen} {int(seen) + 999999} {returned}")
                       for m in row["marks"]]),
        ):
            with self.subTest(field=key), self.assertRaises(ValueError):
                peer.check({**row, key: value}, name, pin)
