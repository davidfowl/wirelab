"""Check the ordinary admission gates separately from worker-clock observations."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import confirm_peer, confirm_replay as trial, cutoff, full, skew, test_lone_head
from .. import dispatch

HERE = test_lone_head.HERE


class Cost(unittest.TestCase):
    def test_split(self):
        pins = trial.vacancy_gate.public.pins(trial.PINS["plain"])
        for suffix, passes, rounds in (
            ("", [1, 4, 5, 7, 8, 9, 10], [20, 36]),
            ("-reverse", [1, 2, 5, 8, 9], [7, 23, 16, 37]),
        ):
            path = HERE / ("confirm-split" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(dispatch.replay(path, bool(suffix), pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if r["passed"]], passes)
            samples = [cutoff.inspect(r) for r in rows if "trace" in r and not r["passed"]]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)

    def test_records(self):
        for suffix, passes in (("", [2]), ("-reverse", [0, 2, 4])):
            path = HERE / ("confirm-clocks" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(trial.replay(path, bool(suffix)), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if r["passed"]], passes)
            self.assertTrue(all(cutoff.inspect(r)[1] for r in rows if not r["passed"]))

    def test_unclipped(self):
        with gzip.open(HERE / "confirm-clocks.jsonl.gz") as stream:
            next(stream)
            row = json.loads(next(stream))
        for i, line in enumerate(row["marks"]):
            if not line.startswith("visit "):
                continue
            fields = line.split()
            before, spent, result = map(int, fields[-3:])
            average = before - before // 8 + min(spent, 400000) // 8
            if average != result:
                fields[-1] = str(average)
                row["marks"][i] = " ".join(fields)
                break
        else:
            self.fail("no clipped sample")
        with self.assertRaisesRegex(ValueError, "cost update"):
            trial.updates(row)

    def test_admission(self):
        with redirect_stdout(StringIO()):
            with (HERE / "confirm-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, trial.STORE, False), 0)
            with (HERE / "confirm-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, trial.STORE), 0)

    def test_stalled(self):
        for group in ("unseparated", "separated"):
            name = "confirm-" + group
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp) / "peer.trace"
                self.assertEqual(confirm_peer.replay(HERE / (name + ".jsonl"), trace), 0)
                self.assertEqual(trace.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                result = test_lone_head.judge(trace, "ns")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("violates independent_reply", result.stdout)
                for line in (HERE / (name + ".jsonl")).read_text().splitlines():
                    r = json.loads(line)
                    self.assertEqual("separated" in r, group == "separated")
                    r["separated"] = r["reuse"] + 1
                    with self.assertRaisesRegex(ValueError, "reuse before separation"):
                        confirm_peer.check(r, r["mode"])

    def test_combined_visit(self):
        path = HERE / "confirm-peer.jsonl"
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "six replies"):
            confirm_peer.replay(path)
        first, late = map(json.loads, path.read_text().splitlines())
        self.assertEqual(first["mode"], "normal")
        marks = [m.split() for m in late["marks"] if m.startswith("visit ")]
        combined, = [m for m in marks if m[8] == "2"]
        self.assertEqual(sum(int(m[8]) for m in marks), 6)
        self.assertEqual(combined[7], "2")
        self.assertLess(late["verified"], int(combined[11]))
