"""Offline controls for the listener backlog comparison."""
from copy import deepcopy
from itertools import permutations
from unittest import TestCase

from .capture import HERE, ARMS, schedule, limit
from .report import check, factors


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = factors.read(HERE / "trials.jsonl")

    def test_matched_launches(self):
        arms = ("stock", "large", "repeat")
        self.assertEqual(ARMS, arms)
        expected = [(batch, arm) for batch, order in enumerate(permutations(arms), 1) for arm in order]
        self.assertEqual(list(schedule()), expected)
        self.assertEqual([(r["batch"], r["arm"]) for r in self.rows], expected)
        self.assertEqual({r["binary"] for r in self.rows}, {self.pins["board"]})
        groups = check(self.pins, self.rows)
        self.assertEqual(len(groups), 54)
        self.assertEqual(len({tuple(g["wave_ns"]) for g in groups}), 54)
        for arm, backlog in zip(arms, (128, 1024, 128), strict=True):
            self.assertEqual(limit(arm), backlog)
            windows = [g for r in self.rows if r["arm"] == arm for g in r["cycles"]]
            self.assertEqual(len(windows), 18)
            for g in windows:
                self.assertEqual(g["limit"], backlog)
                self.assertGreater(g["dial_ns"], 0)
                self.assertEqual((g["connected"]["peers"], g["checked"], g["final_checked"]),
                                 (1000, 16_000, 1000))

    def test_bad_launch(self):
        for name, change in (
            ("missing run", lambda rows: rows.pop()),
            ("wrong order", lambda rows: rows.reverse()),
            ("swapped label", lambda rows: rows[0].update(arm="large")),
            ("missing group", lambda rows: rows[1]["cycles"].pop()),
            ("client as server", lambda rows: rows[2].update(binary=self.pins["client"])),
        ):
            rows = deepcopy(self.rows)
            change(rows)
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(self.pins, rows)

    def test_duplicate_measurement(self):
        # Keep a valid launch order and coherent process clocks.
        rows = deepcopy(self.rows)
        source, target = [r for r in rows if r["arm"] == "large"][:2]
        target.update(source, batch=target["batch"])
        with self.assertRaises(ValueError):
            check(self.pins, rows)

    def test_different_build(self):
        with self.assertRaises(ValueError):
            check(dict(self.pins, board="0" * 64), self.rows)

    def test_bad_group(self):
        for arm, change in (
            ("stock", dict(limit=1024)), ("repeat", dict(limit=1024)), ("large", dict(limit=128)),
            ("large", dict(dial_ns=0)), ("stock", dict(dial_ns=-1)),
            ("repeat", dict(final_checked=999)), ("large", dict(checked=15_999)),
        ):
            rows = deepcopy(self.rows)
            row = next(r for r in rows if r["arm"] == arm)
            row["cycles"][-1].update(change)
            with self.subTest(arm=arm, change=change), self.assertRaises(ValueError):
                check(self.pins, rows)
