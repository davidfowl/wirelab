"""Recheck notifications, the stalled-peer counterexample, and both original gates."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import cutoff, first_idle, full, lone_peer, lone_replay, move_aligned, move_replay, skew, vacancy_gate

HERE = move_replay.HERE
STORE = "b703c314a6cc7451ce84f89d333799872ee5f8ad6b30debf238dd26cc0bda672"


def judge(trace, unit):
    tool = os.environ.get("VIGIL", move_replay.MODEL.parents[2] / "vigil/bin/vigil")
    return subprocess.run([tool, "judge", move_replay.MODEL, trace, "--unit", unit],
                          text=True, capture_output=True, timeout=30)


class LoneHead(unittest.TestCase):
    def test_handover(self):
        for reverse in (False, True):
            name = "lone-reverse" if reverse else "lone"
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp) / "observed.trace"
                status = move_replay.replay(HERE / (name + ".jsonl"), reverse, trace, move_aligned.LONE)
                self.assertEqual(status, 0)
                self.assertEqual(trace.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                result = judge(trace, "ms")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_held_worker(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            trace = Path(tmp) / "observed.trace"
            self.assertEqual(lone_peer.replay(HERE / "lone-peer.jsonl", trace), 0)
            self.assertEqual(trace.read_bytes(), (HERE / "lone-peer.trace").read_bytes())
            result = judge(trace, "ns")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("violates independent_reply", result.stdout)
            coarse = HERE / "lone-peer-ms.trace"
            lines = trace.read_text().splitlines()
            for i, line in enumerate(lines):
                if "(1)" in line:
                    mark, stamp = line.rsplit(" ", 1)
                    lines[i] = f"{mark} {int(stamp) // 1_000_000}"
            self.assertEqual(lines, coarse.read_text().splitlines())
            # Same-millisecond marks hide the violation on this recording.
            result = judge(coarse, "ms")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("FAIL lone late: every property holds", result.stdout.splitlines())

    def test_choices(self):
        for suffix, passes in (("", [2]), ("-reverse", [1])):
            path = HERE / ("lone-clocks" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(lone_replay.replay(path, bool(suffix)), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if r["passed"]], passes)

    def test_false_skip(self):
        with gzip.open(HERE / "lone-clocks.jsonl.gz") as stream:
            row = list(map(json.loads, stream))[1]
        marks = row["marks"]
        i = next(i for i, line in enumerate(marks) if line.startswith("visit ") and line.split()[4] == "4")
        fields = marks[i].split()
        fields[14] = "2"
        marks[i] = " ".join(fields)
        with self.assertRaisesRegex(ValueError, "decision differs"):
            lone_replay.decisions(row)

    def test_capacity(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(first_idle.replay(HERE / "lone-idle.jsonl", vacancy_gate.LONE_HEAD), 0)
            with (HERE / "lone-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "lone-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)

    def test_split(self):
        pins = vacancy_gate.public.pins(vacancy_gate.LONE_HEAD)
        for suffix, misses, rounds in (
            ("", [4, 8], [40]),
            ("-reverse", list(range(1, 12)), [31, 37, None, 30, None, 33]),
        ):
            path = HERE / ("lone-split" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(vacancy_gate.dispatch.replay(path, bool(suffix), pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            samples = [cutoff.inspect(rows[i]) for i in misses if "trace" in rows[i]]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)

    def test_first_sender_need_not_close(self):
        with gzip.open(HERE / "lone-split-reverse.jsonl.gz") as stream:
            rows = list(map(json.loads, stream))
        for i, earliest, closing, left in ((8, 7, 6, 16_832), (10, 3, 3, 301_285)):
            trace = rows[i]["trace"]
            owners = trace["clients"]
            self.assertIs(min(owners, key=lambda c: c["sends"][-1]), owners[earliest])
            self.assertEqual([n for n, c in enumerate(owners) if c.get("announced")], [closing])
            deadline = trace["waiter"]["start"] + move_replay.LIMIT
            self.assertEqual(deadline - owners[closing]["verified"][-1], left)
            self.assertGreater(trace["waiter"]["received"], deadline)
