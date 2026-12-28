"""Replay the send counts, verified responses and unchanged split failures."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import armed_reuse, buffer_calls, cutoff, full, skew, vacancy_gate as gate

HERE = Path(__file__).resolve().parent


class BufferChecks(unittest.TestCase):
    def test_counts(self):
        for suffix, pins in (("calls", buffer_calls.PINS), ("control", buffer_calls.CONTROL)):
            with redirect_stdout(StringIO()):
                buffer_calls.replay(HERE / f"one-buffer-{suffix}.jsonl", pins)

    def test_changed_path(self):
        control = json.loads((HERE / "one-buffer-control.jsonl").read_text())
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "changed.jsonl"
            for calls in ({"sendto": [41, 0]}, {"sendmsg": [40, 0]}, {"sendmsg": [41, 1]}):
                path.write_text(json.dumps(dict(control, calls=calls)))
                with self.subTest(calls=calls), self.assertRaisesRegex(ValueError, "unexpected send trace"):
                    buffer_calls.replay(path, buffer_calls.CONTROL)

    def test_reuse(self):
        path = HERE / "one-buffer-reuse.jsonl"
        with redirect_stdout(StringIO()):
            self.assertEqual(armed_reuse.replay(path, policy="single"), 0)
            with self.assertRaises(ValueError):
                armed_reuse.replay(path)

    def test_store(self):
        with redirect_stdout(StringIO()):
            with (HERE / "one-buffer-full.jsonl").open() as src:
                self.assertEqual(full.replay(src, buffer_calls.STORE, False), 0)
            with (HERE / "one-buffer-skew.jsonl").open() as src:
                self.assertEqual(skew.replay(src, buffer_calls.STORE), 0)

    def test_split(self):
        pins = gate.public.pins(gate.ONE_BUFFER)
        for suffix, misses, rounds, floors in (
                ("", [0, 2, 4, 6, 8, 10], [3, 29, 38], 0),
                ("-reverse", [0, 1, 2, 3, 4, 6, 7, 9, 10, 11], [6, 31, 4, 20, 37], 3)):
            path = HERE / f"one-buffer-split{suffix}.jsonl.gz"
            with redirect_stdout(StringIO()):
                self.assertEqual(gate.dispatch.replay(path, bool(suffix), pins), 1)
            with gzip.open(path) as src:
                rows = list(map(json.loads, src))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            traced = [rows[i] for i in misses if "trace" in rows[i]]
            samples = [cutoff.inspect(r) for r in traced]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)
            timing = [gate.dispatch.path(r["trace"]) for r in traced]
            self.assertTrue(all(v["elapsed"] - v["tail"] >= gate.dispatch.LIMIT for v in timing))
            self.assertEqual(sum(v["floor"] >= gate.dispatch.LIMIT for v in timing), floors)
