"""Reproduce all worker outcomes and the original one-second failures."""
from collections import Counter
import gzip
import json
from contextlib import redirect_stdout
from io import StringIO
import unittest

from . import look_turn as probe, vacancy_gate


class LookTurn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {}
        for pending, name in ((False, "look"), (True, "pending")):
            for reverse in (False, True):
                path = probe.HERE / (name + ("-reverse" if reverse else "") + ".jsonl.gz")
                cls.runs[pending, reverse] = path, list(probe.records(path, reverse, pending))

    def test_recorded(self):
        for (pending, reverse), (path, rows) in self.runs.items():
            with self.subTest(name=path), redirect_stdout(StringIO()):
                self.assertEqual(probe.replay(path, reverse, pending), 1)
                passes = 3 if reverse and not pending else 1
                self.assertEqual(sum(r["passed"] for r, _, _ in rows), passes)
                self.assertEqual(sum(not r["passed"] and p["elapsed"] - p["tail"] < 10**9
                                     for r, p, _ in rows), int(not pending and reverse))
                counts = sum((d[0] for _, _, d in rows if d), Counter())
                outcomes = ("same", "newer", "none", "drained", "suppressed")
                expected = {(False, False): (223, 0, 7, 130, 0), (False, True): (237, 1, 5, 92, 0),
                            (True, False): (327, 2, 7, 168, 1), (True, True): (282, 0, 16, 149, 0)}
                self.assertEqual(tuple(counts[k] for k in outcomes), expected[pending, reverse])
                self.assertEqual(counts.total(), 936)
                for _, _, detail in rows:
                    if detail:
                        self.assertFalse({"full", "closed", "ending"} & detail[1].keys())

    def test_pair_by_room_and_turn(self):
        _, reverse = self.runs[False, True]
        row, _, data = reverse[4]
        lines = row["marks"]
        # A delayed hint can find a newer publication of the same watch.
        i = lines.index("take 0 218 219")
        self.assertIn((218, 219, "newer"), data[2])
        self.assertEqual(probe.analyze(dict(row, marks=lines[::-1]))[:2], data[:2])
        for replacement, reason in (([], "unmatched"), ([lines[i]] * 2, "duplicate"),
                                    (["take 0 218 217"], "older"), (["drain 0 218 2"], "drain"),
                                    (["take 1 218 219"], "room")):
            with self.subTest(line=replacement), self.assertRaisesRegex(ValueError, reason):
                probe.analyze(dict(row, marks=lines[:i] + replacement + lines[i+1:]))

    def test_public_deadline(self):
        path = probe.HERE / "pending-split.jsonl.gz"
        pins = vacancy_gate.public.pins(vacancy_gate.PENDING_LOOK)
        self.assertEqual(vacancy_gate.PENDING_LOOK, probe.look_capture.PENDING["plain"])
        with redirect_stdout(StringIO()):
            self.assertEqual(vacancy_gate.dispatch.replay(path, False, pins), 1)
        with gzip.open(path) as stream:
            rows = list(map(json.loads, stream))
        self.assertEqual([sum(r["passed"] for r in group) for group in (rows[:6], rows[6:])], [2, 2])
        misses = [probe.dispatch.path(r["trace"]) for r in rows[6:] if not r["passed"]]
        self.assertEqual([(m["elapsed"] - m["tail"], m["elapsed"]) for m in misses
                          if m["elapsed"] - m["tail"] < 10**9], [(997607999, 1000101028)])

    def test_one_suppression(self):
        _, forward = self.runs[True, False]
        row, _, _ = forward[3]
        lines = row["marks"]
        line, = (s for s in lines if s.startswith("visit 1 119 "))
        self.assertEqual(line.split()[3:5], ["70638", "4"])
        self.assertIn("drain 1 118 0", lines)
        for old, new, reason in (("70638", "50000", "quick"), ("70638 4", "70638 1", "unmatched")):
            with self.subTest(edit=new), self.assertRaisesRegex(ValueError, reason):
                probe.analyze(dict(row, marks=[s.replace(old, new) if s == line else s for s in lines]), True)
        with self.assertRaisesRegex(ValueError, "hint"):
            probe.analyze(row, False)
        self.assertEqual(probe.outcome("drain", 3, 1), "ending")
