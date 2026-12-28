"""Offline controls for the order of observations and admission clocks."""
from copy import deepcopy
from itertools import pairwise, permutations, product
from operator import setitem
import subprocess
from unittest import TestCase

from .capture import HERE, schedule
from .report import factors, check


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = factors.read(HERE / "trials.jsonl")

    def test_schedule_and_carryover(self):
        arms = ("watch", "net", "watchSteps", "netSteps")
        jobs = list(schedule())
        self.assertCountEqual(jobs, product(range(1, 5), arms))
        batches = [[arm for n, arm in jobs if n == batch] for batch in range(1, 5)]
        for position in zip(*batches, strict=True):
            self.assertCountEqual(position, arms)
        # Do not count the transition from one batch to the next.
        self.assertCountEqual([pair for order in batches for pair in pairwise(order)],
                              permutations(arms, 2))
        self.assertEqual([(r["batch"], r["arm"]) for r in self.rows], jobs)
        self.assertEqual(len(check(self.pins, self.rows)), 48)
        with self.assertRaisesRegex(ValueError, "launch order"):
            check(self.pins, self.rows[::-1])

    def test_reversed_launches(self):
        pins, rows = factors.read(HERE / "reverse.jsonl")
        self.assertEqual(pins, self.pins)
        self.assertEqual(list(schedule(True)), list(reversed(list(schedule()))))
        before = {tuple(g["wave_ns"]) for g in check(self.pins, self.rows)}
        after = {tuple(g["wave_ns"]) for g in check(pins, rows, reverse=True)}
        self.assertEqual(len(before | after), 96)
        with self.assertRaises(ValueError):
            check(pins, rows)

    def test_bad_observation(self):
        def early(g):
            marks = g["marks"]
            marks[-3], marks[-2] = marks[-2], marks[-3]

        for name, change in (
            ("partial park", lambda g: setitem(g["marks"][-3], 1, 999)),
            ("missing empty barrier", lambda g: g["marks"].remove(["empty", 1000])),
            ("early warm", early),
            ("zero dial time", lambda g: g.update(dial_ns=0)),
            ("wrong start", lambda g: setitem(g["admission_ns"], 0, g["admission_ns"][0] + 1)),
            ("wrong end", lambda g: setitem(g["admission_ns"], -1, g["admission_ns"][-1] + 1)),
            ("rollback", lambda g: setitem(g["admission_ns"], 2, g["admission_ns"][1] - 1)),
            ("missing counter", lambda g: g["counters"].pop()),
            ("allocation rollback", lambda g: setitem(g["counters"][2], 0, g["counters"][1][0] - 1)),
            ("collection rollback", lambda g: setitem(g["counters"][0], 3, g["counters"][1][3] + 1)),
        ):
            rows = deepcopy(self.rows)
            group = next(r for r in rows if r["arm"] == "watchSteps")["cycles"][1]
            change(group)
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(self.pins, rows)

    def test_counter_rollback_between_groups(self):
        rows = deepcopy(self.rows)
        first, second = rows[0]["cycles"][:2]
        # Both groups still increase internally. They share a process.
        second["counters"][0][0] = first["counters"][-1][0] - 1
        with self.assertRaisesRegex(ValueError, "GC counters"):
            check(self.pins, rows)

    def test_wrong_executable(self):
        rows = deepcopy(self.rows)
        rows[0]["binary"] = self.pins["client"]
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            check(self.pins, rows)

    def test_duplicate_groups(self):
        rows = deepcopy(self.rows)
        source, target = [r for r in rows if r["arm"] == "net"][:2]
        target.update(source, batch=target["batch"])
        with self.assertRaisesRegex(ValueError, "duplicate wave series"):
            check(self.pins, rows)

    def test_lean_rejects_reversed_middle_clock(self):
        result = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Phases.lean"],
                                input="3 7 8 6 9 11\n", text=True, capture_output=True, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nondecreasing CPU stamps", result.stderr)
        self.assertEqual(result.stdout, "")
