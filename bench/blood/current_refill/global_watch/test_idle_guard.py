"""Retain the counterexamples as well as successful admission and wake checks."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
import unittest

from . import armed_reuse, coincident, cutoff, full, guard_calls, skew, test_eight_split, vacancy_gate

HERE = Path(__file__).parent
STORE = "42c0205824b3a2d8b5eba2d1da30e022c5d68ceaf06f01cc55e2f2e832395f34"


class IdleChecks(unittest.TestCase):
    def test_store(self):
        with redirect_stdout(StringIO()):
            with (HERE / "idle-guard-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "idle-guard-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)

    def test_reuse(self):
        path = HERE / "idle-guard-reuse.jsonl"
        with redirect_stdout(StringIO()):
            self.assertEqual(armed_reuse.replay(path, policy="quiet"), 0)
            with self.assertRaises(ValueError):
                armed_reuse.replay(path, policy="fixed")

    def test_controls(self):
        # Count send calls only in the short, complete-write control.
        self.assertEqual(guard_calls.counts(dict(checked=104, calls={
            "sendto": [104, 0], "epoll_wait": [123, 0], "write": [99, 0]})), (123, 99))
        for field, replacement in (("sendto", [103, 0]), ("epoll_wait", [55, 1]), ("write", [1, 1])):
            calls = {"sendto": [104, 0], "epoll_wait": [55, 0], "write": [1, 0]}
            calls[field] = replacement
            with self.subTest(field=field), self.assertRaises(ValueError):
                guard_calls.counts(dict(checked=104, calls=calls))

    def test_counts(self):
        for reverse, suffix in enumerate(("", "-reverse")):
            path = HERE / f"idle-guard-calls{suffix}.jsonl"
            with redirect_stdout(StringIO()):
                guard_calls.replay(path, reverse)
            pairs = {}
            for row in map(json.loads, path.read_text().splitlines()):
                pairs.setdefault(row["watches"], {})[row["name"]] = guard_calls.counts(row)
            self.assertEqual(len(pairs), 3)
            for pair in pairs.values():
                self.assertLess(pair["quiet"][0], pair["fixed"][0])
                self.assertGreater(pair["quiet"][1], pair["fixed"][1])

    def test_waiters(self):
        failures = ([1, 2, 4, 6, 7, 9, 10, 11], [0, 1, 2, 3, 4, 6, 7, 8, 9])
        observed = []
        pins = vacancy_gate.public.pins(vacancy_gate.IDLE_GUARD)
        for reverse, suffix in enumerate(("", "-reverse")):
            path = HERE / f"idle-guard-split{suffix}.jsonl.gz"
            with redirect_stdout(StringIO()):
                self.assertEqual(vacancy_gate.dispatch.replay(path, reverse, pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, row in enumerate(rows) if not row["passed"]], failures[reverse])
            cutoff.cross_check([cutoff.inspect(row) for row in rows if "trace" in row])
            observed.extend(rows)
        test_eight_split.judge(self, observed, count=12)
        waves = [coincident.analyze("idle-guard", row) for row in observed if "trace" in row]
        coincident.cross_check(waves)
        self.assertEqual(coincident.totals(waves), (12, 9, 7, 1, 0, 0))
