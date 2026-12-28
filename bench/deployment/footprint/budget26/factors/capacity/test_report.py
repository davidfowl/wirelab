"""Offline controls for the independent capacity contrasts and miss counts."""
from collections import Counter
from copy import deepcopy
from itertools import permutations, product
import subprocess
from unittest import TestCase

from . import capture, report


class Schedule(TestCase):
    def test_orders(self):
        for design in (capture.MODES, capture.PLACEMENTS):
            with self.subTest(design=design):
                self.check_orders(design)

    def check_orders(self, design):
        jobs = list(capture.schedule(design))
        self.assertEqual(len(jobs), 54)
        self.assertEqual(len(set(jobs)), len(jobs))
        orders = []
        for batch in report.BATCHES:
            arms = [a for b, a, _ in jobs if b == batch]
            self.assertEqual(arms, [a for a in arms[::3] for _ in range(3)])
            orders.append(tuple(arms[::3]))
        self.assertCountEqual(orders, permutations(capture.ARMS))
        for arm in capture.ARMS:
            modes = [tuple(m for b, a, m in jobs if a == arm and b == batch)
                     for batch in report.BATCHES]
            self.assertCountEqual(modes, permutations(design))

    def test_command_and_affinity(self):
        pace = capture.pace
        original = pace.command
        for mode, cpus, procs in (("one", "4", 1), ("wide", "3,4", 1), ("two", "3,4", 2),
                                  ("cpu3", "3", 1), ("cpu4", "4", 1), ("both", "3,4", 1)):
            with capture.placement(mode):
                self.assertEqual(pace.SERVER, {0, 1, 2})
                self.assertEqual(pace.DRIVER, set(map(int, cpus.split(","))))
                self.assertTrue(pace.SERVER.isdisjoint(pace.DRIVER))
                self.assertEqual(pace.command(["client"]), ["taskset", "-c", cpus, "env",
                    "WIRELAB_PERIOD=50000000ns", f"GOMAXPROCS={procs}", "client"])
            self.assertIs(pace.command, original)

    def test_streak_boundaries(self):
        cases, expected = [], []
        for length in range(1, 8):
            for offsets in product((-1, 0, 1), repeat=length):
                finishes = [10 * i + offset for i, offset in enumerate(offsets, 1)]
                cases.append(" ".join(map(str, [10, *finishes])))
                # Count complete runs by splitting at every on-time wave.
                flags = "".join("L" if d > 0 else "." for d in offsets)
                runs = sum(bool(part) for part in flags.split("."))
                expected.append(f"{runs} {flags.count('L') - runs}")
        actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                          capture.HERE / "Streaks.lean"], text=True,
                                         input="\n".join(cases) + "\n", timeout=90)
        self.assertEqual(actual.splitlines(), expected)

    def test_inherited_short_miss(self):
        # 55 ms then 46 ms. The third wave catches up exactly at 150 ms.
        group = dict(release_lag_ns=[0, 5_000_000, 1_000_000, 0],
                     wave_ns=[55_000_000, 46_000_000, 49_000_000, 50_000_001],
                     progress=[[0, 0, 0, n, 1000 - n, 0] for n in (2, 10, 0, 1)])
        self.assertEqual(report.counts(group), Counter(first=2, continued=1, short=1, late=13))


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.trials = report.factors.read(capture.HERE / "trials.jsonl")

    def test_slot_count(self):
        rows = deepcopy(self.trials)
        rows[1]["gomaxprocs"] = 2
        with self.assertRaisesRegex(ValueError, "processor count"):
            report.validate(self.pins, rows, set())

    def test_driver_on_server_cpu(self):
        rows = deepcopy(self.trials)
        rows[0]["cycles"][0]["driver_cpus"] = [2]
        with self.assertRaisesRegex(ValueError, "affinity"):
            report.validate(self.pins, rows, set())

    def test_duplicate_trial(self):
        rows = deepcopy(self.trials)
        rows[1]["cycles"] = deepcopy(rows[2]["cycles"])
        rows[1]["total_cpu_ns"] = rows[2]["total_cpu_ns"]
        with self.assertRaisesRegex(ValueError, "duplicate wave series"):
            report.validate(self.pins, rows, set())

    def test_repeat_must_use_stock(self):
        rows = deepcopy(self.trials)
        repeat = next(t for t in rows if t["arm"] == "repeat")
        repeat["binary"] = self.pins["library/Store"]
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            report.validate(self.pins, rows, set())

    def test_order(self):
        rows = deepcopy(self.trials)
        rows[1], rows[2] = rows[2], rows[1]
        with self.assertRaisesRegex(ValueError, "order"):
            report.validate(self.pins, rows, set())


class Placement(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.trials = report.factors.read(capture.HERE / "placement.jsonl")

    def test_both_conditions_are_strict(self):
        self.assertTrue(report.improves(Counter(first=-1, fewer=7, more=6)))
        self.assertFalse(report.improves(Counter(first=-5, fewer=6, more=6)))
        self.assertFalse(report.improves(Counter(first=0, fewer=8, more=5)))
        self.assertFalse(report.improves(Counter(first=1, fewer=9, more=4)))

    def test_swapped_single_cpu(self):
        rows = deepcopy(self.trials)
        rows[0]["cycles"][0]["driver_cpus"] = [4]
        with self.assertRaisesRegex(ValueError, "affinity"):
            report.validate(self.pins, rows, set(), capture.PLACEMENTS)

    def test_reuse_of_previous_experiment(self):
        _, previous = report.factors.read(capture.HERE / "trials.jsonl")
        rows = deepcopy(self.trials)
        rows[1]["cycles"] = previous[0]["cycles"]
        rows[1]["total_cpu_ns"] = previous[0]["total_cpu_ns"]
        seen = {tuple(g["wave_ns"]) for g in previous[0]["cycles"]}
        with self.assertRaisesRegex(ValueError, "duplicate wave series"):
            report.validate(self.pins, rows, seen, capture.PLACEMENTS)

    def test_cannot_relabel_two_slots_as_wider_placement(self):
        rows = deepcopy(self.trials)
        rows[2]["gomaxprocs"] = 2
        with self.assertRaisesRegex(ValueError, "processor count"):
            report.validate(self.pins, rows, set(), capture.PLACEMENTS)
