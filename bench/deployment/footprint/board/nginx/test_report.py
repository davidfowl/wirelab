"""Offline controls for the TaskBoard and nginx comparison."""
from copy import deepcopy
from itertools import permutations
from unittest import TestCase

from ..report import factors
from .capture import HERE
from .report import validate


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = factors.read(HERE / "trials.jsonl")

    def test_balanced_work(self):
        windows = validate(self.pins, self.rows)
        self.assertEqual(len(windows), 72)
        self.assertEqual(sum(g["checked"] for g in windows), 1_152_000)
        self.assertEqual(sum(g["final_checked"] for g in windows), 72_000)
        orders = []
        for batch in range(1, 7):
            arms = [r["arm"] for r in self.rows if r["batch"] == batch]
            self.assertEqual(arms.pop(0 if batch % 2 else -1), "nginx")
            orders.append(tuple(arms))
        self.assertCountEqual(orders, permutations(("stock", "cached", "repeat")))
        for row in self.rows:
            self.assertEqual(row["processes"], 3 if row["arm"] == "nginx" else 1)
            self.assertEqual(len(row["process_cpu_ns"]), row["processes"])
            self.assertEqual(sum(row["process_cpu_ns"]), row["total_cpu_ns"])
            for g in row["cycles"]:
                self.assertEqual(g["senders"], 1000)
                for lag, span, counts in zip(g["release_lag_ns"], g["wave_ns"], g["progress"], strict=True):
                    self.assertEqual(lag + span > 50_000_000, counts[4] < 1000)

    def test_process_accounting(self):
        for name, change in (
            ("missing launch", lambda rows: rows.pop()),
            ("nginx position", lambda rows: rows.reverse()),
            ("wrong executable", lambda rows: rows[0].update(binary=self.pins["stock/Store"])),
            ("omitted workers", lambda rows: rows[0].update(
                processes=1, process_cpu_ns=[rows[0]["total_cpu_ns"]])),
            ("extra C# worker", lambda rows: rows[1].update(
                processes=2, process_cpu_ns=[1, rows[1]["total_cpu_ns"] - 1])),
            ("missing clock", lambda rows: rows[0]["process_cpu_ns"].pop()),
            ("wrong sum", lambda rows: rows[0].update(total_cpu_ns=rows[0]["total_cpu_ns"] + 1)),
            ("negative clock", lambda rows: rows[0].update(
                process_cpu_ns=[-1, 2, rows[0]["total_cpu_ns"] - 1])),
            ("overlapping CPU", lambda rows: rows[0]["cycles"][0].update(close_cpu_ns=rows[0]["total_cpu_ns"])),
        ):
            rows = deepcopy(self.rows)
            change(rows)
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(self.pins, rows)

    def test_bad_window(self):
        def flip_miss(g):
            counts = g["progress"][0]
            counts[:] = [0, 1, 0, 0, 999, 0] if counts[4] == 1000 else [0, 0, 0, 0, 1000, 0]

        for name, change in (
            ("master owns a socket", lambda g: g.update(sockets=[1, 499, 500])),
            ("missing worker CPU", lambda g: g.update(process_cpu_ns=[g["cpu_ns"], 0, 0])),
            ("missing close clock", lambda g: g.update(process_close_ns=[0, 0, 0])),
            ("wrong width", lambda g: g.update(senders=4)),
            ("partial reuse", lambda g: g.update(final_checked=999)),
            ("socket still present", lambda g: g["drained"].update(peers=1)),
            ("impossible PSS", lambda g: g["end"]["pss"].update(Pss=1)),
            ("short schedule", lambda g: g["progress"].pop()),
            ("wrong period", lambda g: g.update(interval_ns=49_999_999)),
            ("false deadline", flip_miss),
        ):
            rows = deepcopy(self.rows)
            change(rows[0]["cycles"][0])
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate(self.pins, rows)

    def test_duplicate_launch(self):
        rows = deepcopy(self.rows)
        # First and last launches are nginx with different batch numbers.
        rows[-1] = dict(rows[0], batch=6)
        with self.assertRaises(ValueError):
            validate(self.pins, rows)
