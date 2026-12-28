"""Check ownership and strict admission independently on the combined Blood build."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import cutoff, first_idle, full, move_aligned, move_replay, reply_replaced, skew, vacancy_gate

HERE = move_replay.HERE
PUBLIC = vacancy_gate.WORKER_BUFFERS
STORE = reply_replaced.WORKER_BUFFERS


class WorkerBuffers(unittest.TestCase):
    def test_handover(self):
        tool = os.environ.get("VIGIL", move_replay.MODEL.parents[2] / "vigil/bin/vigil")
        for reverse in (False, True):
            name = "buffers-reverse" if reverse else "buffers"
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp) / "observed.trace"
                status = move_replay.replay(HERE / (name + ".jsonl"), reverse, trace, move_aligned.BUFFERS)
                self.assertEqual(status, 0)
                self.assertEqual(trace.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                result = subprocess.run([tool, "judge", move_replay.MODEL, trace, "--unit", "ms"],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_controls(self):
        row = json.loads((HERE / "buffers.jsonl").read_text().splitlines()[1])
        case = ("1", 350_000_000, "buffers")
        for changes, reason in (
            (dict(announced=False), "announced return"),
            (dict(sha256=vacancy_gate.ARMED_MOVE), "case or failure"),
            (dict(checks=row["checks"][1:]), "wave order"),
            (dict(target_ns=row["target_ns"] + 1), "scheduled return"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                move_replay.assess(dict(row, **changes), case, move_aligned.BUFFERS)

    def test_capacity(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(first_idle.replay(HERE / "buffers-idle.jsonl", PUBLIC), 0)
            with (HERE / "buffers-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "buffers-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)

    def test_split(self):
        pins = vacancy_gate.public.pins(PUBLIC)
        for suffix, misses, rounds in (
            ("", [6, 7, 8, 9, 11], [20, 40, 32, None, 32]),
            ("-reverse", [0, 1, 2, 4, 5, 8, 9, 10], [25, 29, 34]),
        ):
            path = HERE / ("buffers-split" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(vacancy_gate.dispatch.replay(path, bool(suffix), pins), int(bool(misses)))
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            samples = [cutoff.inspect(rows[i]) for i in misses if "trace" in rows[i]]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)

    def test_parked(self):
        for name, pin in (("uploads", PUBLIC), ("replies", STORE)):
            rows = (HERE / f"buffers-{name}.jsonl").read_text().splitlines()
            for n, row in zip((1, 2, 4), map(json.loads, rows), strict=True):
                self.assertEqual((row["watches"], row["sha256"]), (n, pin))
                self.assertGreater(min(row[k] for k in ("client_cpu_ns", "server_cpu_ns", "peak_kib")), 0)
                if name == "replies":
                    self.assertEqual(row["result"], "16 replies through three replacements")
                else:
                    self.assertEqual(row["splits"], 48)
                    self.assertEqual(row["large"], "14 uploads of 200800 bytes")
                    self.assertRegex(row["half"], r"^160 unfinished bodies, a new client served \d+ ms after the first$")
