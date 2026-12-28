"""Recheck both pins, original reuse accounting, capacity and every split miss."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
import unittest

from . import cutoff, full, pressure_pair as pair, skew, vacancy_gate as gate

HERE = Path(__file__).resolve().parent


class PressurePair(unittest.TestCase):
    def test_reuse(self):
        for reverse, suffix in enumerate(("", "-reverse")):
            path = HERE / f"armed-pressure-pairs{suffix}.jsonl"
            with redirect_stdout(StringIO()):
                self.assertEqual(pair.replay(path, bool(reverse)), 0)

    def test_identity(self):
        row = json.loads((HERE / "armed-pressure-pairs.jsonl").read_text().splitlines()[0])
        n, point = next(pair.plan(False))
        for mistake in (dict(sha256=pair.EXAMPLES["registered"]), dict(policy="registered"),
                        dict(slots=9), dict(watches="2"), dict(lost=1), dict(shortest_ms=99)):
            with self.subTest(mistake=mistake), self.assertRaises(ValueError):
                pair.armed_reuse.audit(dict(row, **mistake), n, point, pair.EXAMPLES.copy())

    def test_store(self):
        pin = pair.STORES["registered"]
        with redirect_stdout(StringIO()):
            with (HERE / "armed-pressure-full.jsonl").open() as src:
                self.assertEqual(full.replay(src, pin, False), 0)
            with (HERE / "armed-pressure-skew.jsonl").open() as src:
                self.assertEqual(skew.replay(src, pin), 0)
            pair.calls(HERE / "armed-pressure-calls.jsonl")

    def test_split(self):
        pins = gate.public.pins(gate.ARMED_PRESSURE)
        for suffix, misses, rounds in (
                ("", [1, 3, 4, 5, 6, 7, 8, 9, 10, 11], [35, 11, 34, 6, 34, 30]),
                ("-reverse", [2, 3, 4, 5, 6, 7, 11], [20, 13, 25])):
            path = HERE / f"armed-pressure-split{suffix}.jsonl.gz"
            with redirect_stdout(StringIO()):
                self.assertEqual(gate.dispatch.replay(path, bool(suffix), pins), 1)
            with gzip.open(path) as src:
                rows = list(map(json.loads, src))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            samples = [cutoff.inspect(rows[i]) for i in misses if "trace" in rows[i]]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)
            # No service after the earliest final send could have rescued these cases.
            for paths, _ in samples:
                self.assertGreaterEqual(min(p[-1] for p in paths), gate.dispatch.LIMIT)
