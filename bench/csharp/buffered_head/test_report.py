from copy import deepcopy
import unittest

from bench.csharp.jit_window.report import quiet
from .build import BEFORE, edit
from .check import HERE, amounts, load
from .interior import inside, progress
from .report import validate


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = load(HERE / "trials.jsonl")
        self.held = load(HERE / "held.jsonl")
        self.fixtures = [load(HERE / "controls.jsonl")[0], load(HERE / "direct.jsonl")[0]]
        self.first = self.rows[0]["windows"][0]

    def replay(self):
        return validate(self.rows, self.held, self.fixtures)

    def test_all(self):
        self.assertEqual(len(self.replay()), 2)

    def test_first_read_only_did_not_catch_missing_fragment(self):
        dropped = load(HERE / "controls.jsonl")[-1]
        self.assertEqual(amounts(dropped, True), amounts(self.fixtures[0])[:2])
        dropped["status"] = 0
        with self.assertRaisesRegex(ValueError, "outcome"):
            amounts(dropped, True)

    def test_lost_suspension(self):
        self.fixtures[1]["rows"][2]["suspensions"] = "8191"
        with self.assertRaisesRegex(ValueError, "suspensions"):
            amounts(self.fixtures[1])

    def test_mutant_anchor(self):
        self.assertIn("IsCompletedSuccessfully", edit(BEFORE, "early"))
        with self.assertRaises(ValueError):
            edit(BEFORE * 2, "early")

    def test_stale_held_build(self):
        self.held[1]["ids"]["early"] = self.held[1]["ids"]["stock"]
        with self.assertRaisesRegex(ValueError, "dispatch"):
            self.replay()

    def test_clock_not_nested(self):
        w = self.first
        w["span"] = w["done"]["before"] - w["go"]["after"] + 1
        with self.assertRaisesRegex(ValueError, "scope"):
            self.replay()

    def test_one_missing_poll(self):
        self.first["points"].pop()
        with self.assertRaisesRegex(ValueError, "PSS"):
            self.replay()

    def test_guard_both_edges(self):
        for left, right, ok in ((10, 12, False), (11, 89, True), (11, 90, False)):
            self.assertEqual(inside(100, 90, dict(before=left, after=right)), ok)

    def test_turnover_is_not_progress(self):
        w = deepcopy(self.first)
        for i, s in enumerate(w["points"]):
            s["tasks"] = [[i, "watch", i, 0]]
        result = progress(w)
        self.assertEqual(result["watch"]["matched"], 0)
        self.assertEqual(result["watch"]["unmatched"], result["samples"])
        self.assertEqual(result["watch"]["cpu"], 0)

    def test_missing_interior_is_unknown(self):
        self.first["points"] = self.first["points"][:1]
        self.assertIsNone(progress(self.first))

    def test_regression(self):
        self.first["points"][1]["cpu"] = self.first["points"][0]["cpu"] - 1
        with self.assertRaisesRegex(ValueError, "process"):
            self.replay()

    def test_quiet_counterexample(self):
        w = self.rows[-1]["windows"][1]
        self.assertTrue(quiet(w))
        self.assertEqual(progress(w)["jit"]["cpu"], 25568)
