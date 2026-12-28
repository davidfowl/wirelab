"""Offline controls for the active scaling schedule and its gates."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from . import scale


def rates(*values, cpu=5, exchange=2):
    return {i: (v, cpu, 1, 1, exchange, 3, 100, 100) for i, v in enumerate(values, 1)}


def baseline():
    groups = {}
    for cpus, size in scale.NORMAL:
        for arm in scale.ARMS:
            if arm == "Hyper":
                row = rates(10, 20, 30)
            elif arm in ("two", "four"):
                row = rates(11, 21, 31)
            else:
                row = rates(4, 4, 4, cpu=8, exchange=3)
            groups[cpus, size, arm] = row
    return groups


def decision(groups):
    with redirect_stdout(StringIO()):
        return scale.decision(groups, scale.NORMAL)


class Scaling(unittest.TestCase):
    def test_all_neighbors_and_positions(self):
        for sweep in (True, False):
            first, second = scale.plan(False, sweep), scale.plan(True, sweep)
            self.assertEqual(first[::-1], second)
            for case in (scale.SWEEP if sweep else scale.NORMAL):
                rows = [[arm for i, c, s, arm in points if i == n and (c, s) == case]
                        for points in (first, second) for n in range(1, 4)]
                for col in zip(*rows, strict=True):
                    self.assertCountEqual(col, scale.ARMS)
                self.assertCountEqual([p for row in rows for p in pairwise(row)],
                                      permutations(scale.ARMS, 2))

    def test_restore_cpu_and_runtime_after_exception(self):
        with patch.dict(os.environ, GOMAXPROCS="6", TOKIO_WORKER_THREADS="5"), \
             patch.object(os, "sched_getaffinity", side_effect=[set(range(4)), {0, 1}]), \
             patch.object(os, "sched_setaffinity") as set_mask:
            with self.assertRaisesRegex(RuntimeError, "abort"):
                with scale.machine(2):
                    self.assertEqual(os.getenv("GOMAXPROCS"), "2")
                    self.assertEqual(os.getenv("TOKIO_WORKER_THREADS"), "2")
                    raise RuntimeError("abort")
            set_mask.assert_called_with(0, set(range(4)))
            self.assertEqual(os.getenv("GOMAXPROCS"), "6")
            self.assertEqual(os.getenv("TOKIO_WORKER_THREADS"), "5")

    def setUp(self):
        # Historical observations only supply the measurement format.
        path = Path(__file__).resolve().parents[1] / "queue.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.row = next(r for r in rows if r["clients"] == 1000 and r["arm"] == "four")
        self.point = (self.row["round"], 2, 1000, "four")
        self.row.update(scale.identity(self.point, scale.queue.QUEUE))

    def read(self):
        return scale.read([json.dumps(self.row)], [self.point], scale.queue.QUEUE)

    def test_clocks_and_occupancy(self):
        groups, failures, samples = self.read()
        self.assertFalse(failures)
        self.assertEqual(samples, [(1000, 4, *self.row["occupancy"])])
        value = groups[2, 1000, "four"][self.point[0]]
        result = self.row["result"]
        self.assertEqual(value[3], result["dispatch_us"][1]/1000)
        self.assertEqual(value[4], result["exchange_us"][1]/1000)
        self.row["occupancy"] = [231, 256, 256, 257]
        self.assertTrue(self.read()[1])

    def test_identity_and_missing_points(self):
        with self.assertRaises(ValueError):
            scale.read([], [self.point], scale.queue.QUEUE)
        for key, value in (("driver", "x"), ("sha256", "x"), ("cpus", 4), ("pool", None)):
            with patch.dict(self.row, {key: value}), self.assertRaisesRegex(ValueError, "schedule"):
                self.read()

    def test_incomplete_exchange_or_failed_launch(self):
        self.row["result"]["checked"] -= 1
        with self.assertRaisesRegex(ValueError, "missing replies"):
            self.read()
        self.row["result"] = {"status": "wave failed"}
        self.assertEqual(self.read()[1], [(self.point, "wave failed")])
        self.row["failure"] = "connection lost"
        self.assertEqual(self.read()[1], [(self.point, "connection lost")])

    def test_median_alone_cannot_win(self):
        groups = baseline()
        self.assertEqual(decision(groups), 0)
        for arm in ("two", "four"):
            groups[4, 1000, arm] = rates(9, 22, 29)
        self.assertEqual(decision(groups), 1)

    def test_cannot_switch_winner_or_relax_old_gate(self):
        groups = baseline()
        groups[4, 1000, "two"] = rates(9, 19, 29)
        groups[4, 100, "four"] = rates(9, 19, 29)
        self.assertEqual(decision(groups), 1)
        for change in (dict(cpu=9), dict(exchange=3)):
            groups = baseline()
            groups[4, 1000, "four"] = rates(11, 21, 31, **change)
            self.assertEqual(decision(groups), 1)

    def test_same_variant_in_both_orders(self):
        first, second = baseline(), baseline()
        first[4, 100, "two"] = rates(9, 19, 29)
        second[4, 1000, "four"] = rates(9, 19, 29)
        self.assertEqual(decision(first), 0)
        self.assertEqual(decision(second), 0)
        with redirect_stdout(StringIO()):
            self.assertEqual(scale.decision(first, scale.NORMAL, second), 1)
            self.assertEqual(scale.decision(first, scale.NORMAL, baseline()), 0)
