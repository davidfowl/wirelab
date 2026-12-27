"""Controls for the schedule, executable identities and measurement boundaries."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations
import json
import unittest

from bench.scale.run import command
from .report import HERE, read, report
from .run import BUILDS, SIZE, plan


class Deployment(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))

    def replay(self):
        return read(map(json.dumps, self.rows))[1]

    def test_order_and_predecessors(self):
        rounds = [[key for n, key in plan() if n == i] for i in range(1, 9)]
        self.assertEqual(len(list(plan())), 64)
        for group in [*rounds, *zip(*rounds, strict=True)]:
            self.assertCountEqual(group, BUILDS.keys())
        self.assertCountEqual([pair for group in rounds for pair in pairwise(group)],
                              permutations(BUILDS, 2))
        self.assertEqual(BUILDS["shared"], BUILDS["repeat"])

    def test_capacity(self):
        for name, (engine, _) in BUILDS.items():
            if name != "nginx":
                args = command(engine, ["app", "port"], None, SIZE)
                extra = ["8"] if name in ("blood", "rattle") else []
                self.assertEqual(args, ["app", "port", *extra, "1024"])

    def test_all_builds_measured(self):
        trials = self.replay()
        self.assertEqual(sum(t["checked"] for group in trials.values() for t in group), 1_280_000)
        with redirect_stdout(StringIO()):
            self.assertEqual(report(trials), 0)

    def test_no_missing_repeat_or_reordering(self):
        self.rows[1], self.rows[2] = self.rows[2], self.rows[1]
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[1], self.rows[2] = self.rows[2], self.rows[1]
        self.rows.pop(-2)
        with self.assertRaises(ValueError):
            self.replay()

    def test_cannot_skip_blood_or_hide_failed_wave(self):
        index = next(i for i, t in enumerate(self.rows) if t.get("server") == "blood")
        self.rows[index] = dict(server="blood", round=1, clients=SIZE, status="worker limit")
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[index]["status"] = "wave failed"
        with redirect_stdout(StringIO()):
            self.assertEqual(report(self.replay()), 1)

    def test_matching_builds(self):
        self.rows[-1]["active"] = "0" * 64
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[-1] = self.rows[0]
        self.rows[0]["trim/Http11.dll"] = self.rows[0]["self/Http11.dll"]
        with self.assertRaises(ValueError):
            self.replay()

    def test_readings(self):
        for field, wrong in (("clients", 100), ("checked", 19999), ("after_kib", 0),
                             ("delay_ns", 999_999_999), ("ready_kib", -1)):
            with self.subTest(field=field):
                old = self.rows[1][field]
                self.rows[1][field] = wrong
                with self.assertRaises(ValueError):
                    self.replay()
                self.rows[1][field] = old
