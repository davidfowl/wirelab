"""Keep both deadline verdicts and check the path of the actual arriving peer."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import full, skew, vacancy_gate, vacant_trial as trial

HERE = Path(__file__).parent
STORE = "cbeeb3959beb40e209b8995c803bf94b575ed311c332a75af8acac47eb5556bf"


def rows(path):
    with gzip.open(path, "rt") as stream:
        return list(map(json.loads, stream))


class VacantTrial(unittest.TestCase):
    def test_store(self):
        with redirect_stdout(StringIO()):
            with (HERE / "vacant-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "vacant-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)

    def test_orders(self):
        path = HERE / "vacant.jsonl.gz"
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            trace = Path(tmp) / "out.trace"
            self.assertEqual(trial.replay(path, False, trace), 1)
            self.assertEqual(trace.read_bytes(), (HERE / "vacant.trace").read_bytes())
        cases = rows(path)
        self.assertEqual(sum(r["passed"] for r in cases), 2)
        self.assertEqual([trial.unpack(r)[1] for r in cases if r["marks"]], [1, 1, 1])

    def test_unobserved_eof(self):
        path = HERE / "vacant-reverse.jsonl.gz"
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            trace = Path(tmp) / "out.trace"
            with self.assertRaisesRegex(ValueError, "missing or misplaced EOF"):
                trial.replay(path, True, trace)
            self.assertFalse(trace.exists())

        # Inspect the remaining client timestamps without inventing an EOF.
        cases = rows(path)
        self.assertEqual(len(cases), 6)
        for row, (n, arm) in zip(cases, trial.seat.turnover.service.order(True), strict=True):
            self.assertEqual((row["name"], row["arm"], row["sha256"]), (n, arm, trial.PINS[arm]))
            self.assertFalse(row["passed"])
            parts = trial.seat.dispatch.path(row["trace"])
            self.assertEqual(parts["elapsed"], round(row["waiter_ms"] * 10**6))
            self.assertGreaterEqual(parts["elapsed"] - parts["tail"], 10**9)
        for row in (cases[0], cases[4]):
            self.assertEqual(trial.unpack(row)[1], 1)
        case = cases[2]
        with self.assertRaisesRegex(ValueError, "missing or misplaced EOF"):
            trial.unpack(case)
        waiter = case["trace"]["waiter"]
        marks = [list(map(int, line.split())) for line in case["marks"]]
        new, = [m for m in marks if m[1] == waiter["port"]]
        self.assertEqual((new[0], new[2]), (1, 0))
        old, = [m for m in marks if (m[3], m[11], m[10], m[12]) == (new[3], new[11], new[4], 40)]
        start, end = next((a, b) for port, a, b in case["closes"] if port == old[1])
        self.assertLess(new[5], start)
        self.assertLess(end, new[6])
        self.assertEqual(new[6] - new[5], 125067754)

    def test_release(self):
        row = rows(HERE / "vacant.jsonl.gz")[1]
        view, flag = trial.unpack(row)
        self.assertEqual(flag, 1)
        self.assertLess(view.first, view.start + 10**9)
        self.assertLess(view.verified, view.start + 10**9)
        self.assertGreater(view.closing, view.start + 10**9)
        self.assertLessEqual(view.closing, view.eof)
        self.assertLessEqual(view.eof, view.freed)
        self.assertEqual(view.accepted - view.freed, 12809)
        self.assertFalse(row["passed"])

        def alter(port, value):
            marks = list(row["marks"])
            i = next(i for i, line in enumerate(marks) if int(line.split()[1]) == port)
            marks[i] = value + marks[i][1:]
            return dict(row, marks=marks)

        waiter = row["trace"]["waiter"]["port"]
        with self.assertRaisesRegex(ValueError, "accept path"):
            trial.unpack(alter(waiter, "2"))
        client = row["trace"]["clients"][0]["port"]
        with self.assertRaisesRegex(ValueError, "accept path"):
            trial.unpack(alter(client, "1"))
        # A fallback accept is legal. It is no evidence of using the probe.
        self.assertEqual(trial.unpack(alter(waiter, "0")), (view, 0))

    def test_public(self):
        self.assertEqual(vacancy_gate.VACANT_PROBE, trial.PINS["plain"])
        path = HERE / "vacant-split.jsonl.gz"
        pins = vacancy_gate.public.pins(vacancy_gate.VACANT_PROBE)
        with redirect_stdout(StringIO()):
            self.assertEqual(vacancy_gate.dispatch.replay(path, False, pins), 1)
        cases = rows(path)
        self.assertEqual([sum(r["passed"] for r in group) for group in (cases[:6], cases[6:])], [0, 0])
