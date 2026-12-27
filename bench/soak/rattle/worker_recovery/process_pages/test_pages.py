"""Check the policy witness, preserve the failures and expose limits of aggregates."""
from copy import deepcopy
from unittest import TestCase

from . import quiet, replay
from .replay import cold


class Pages(TestCase):
    def setUp(self):
        folder = replay.HERE / "first"
        self.order = cold.load(folder / "disable")
        self.flags = cold.records(folder / "disable.jsonl")

    def check(self):
        return replay.verify(self.order, self.flags, "disable", False, replay.PINS, replay.LAUNCHER)

    def test_settings(self):
        for phase in ("start", "quiet"):
            for key, value in (("listener", 1), ("client", 0), ("launcher", "0" * 64),
                               ("build", "shared"), ("mode", "inherit")):
                flags = deepcopy(self.flags)
                next(r for r in flags if r["phase"] == phase)[key] = value
                with self.subTest(phase=phase, field=key), self.assertRaises(ValueError):
                    replay.policy(flags, self.order[1], "disable", replay.LAUNCHER)

    def test_missing_observation(self):
        del self.flags[-1]
        with self.assertRaises(ValueError):
            self.check()

    def test_ineligible_can_still_have_advice(self):
        cut = self.order[2][-1]
        self.assertEqual(replay.pages(cut), (0, 284, 0))
        self.check()
        cut["groups"]["hg"]["AnonHugePages"] = 4
        with self.assertRaisesRegex(ValueError, "THP still resident"):
            self.check()

    def test_middle_miss(self):
        result = next(r for r in self.check() if r["work"] == "partial" and r["build"] == "both")
        self.assertEqual(result["levels"], [2340, 2592, 2488])
        self.assertEqual(result["needed"], 18)
        self.assertLessEqual(result["quiet"], result["first"] * 1.10)
        next(r for r in self.order[0] if r["work"] == "partial" and r["build"] == "both")["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.check()

    def test_all_disabled_gaps(self):
        folder = replay.HERE / "review"
        reverse = replay.verify(cold.load(folder / "disable"), cold.records(folder / "disable.jsonl"),
                                "disable", True, replay.PINS, replay.LAUNCHER)
        for records, expected in ((self.check(), [36, 0, 18, 0]), (reverse, [8, 0, 0, 50])):
            candidate = [r for r in records if r["build"] == "both"]
            self.assertEqual([r["needed"] for r in candidate], expected)
            self.assertEqual([r["misses"] for r in candidate], [int(n > 0) for n in expected])
            self.assertFalse(any(r["over"] for r in candidate))
        mixed = next(r for r in reverse if r["build"] == "both" and r["work"] == "mixed")
        self.assertEqual((mixed["new"], mixed["nh_delta"]), (0, -16))
        self.assertEqual((mixed["advised"], mixed["huge"]), ((0, 468), (0, 0)))

    def test_original_counterexample(self):
        scans = cold.load(cold.HERE / "first")[2][6:9]
        self.assertEqual([cold.deficit(*p) for p in cold.gaps(scans)], [(12, 12), (2040, 0)])

    def test_peak_and_progress(self):
        for field in ("steady_min", "free", "prefix_bytes", "driver_ns"):
            order = deepcopy(self.order)
            next(r for r in order[1] if r["work"] == "partial")[field] = 0
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.verify(order, self.flags, "disable", False, replay.PINS, replay.LAUNCHER)
        next(r for r in self.order[0] if r["work"] == "mixed" and r["build"] == "ordinary")["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            self.check()

    def test_polls(self):
        for series in ("first", "review"):
            for mode in replay.MODES:
                points = quiet.points(cold.load(replay.HERE / series / mode)[2])
                self.assertEqual([quiet.polls(*p) for p in points], [7] * 18)

    def test_extra_read(self):
        received, planned, width = next(quiet.points(self.order[2]))
        with self.assertRaisesRegex(ValueError, "unaccounted request bytes"):
            quiet.polls(received + 1, planned, width)
        # A whole extra probe's worth of bytes could pass as an eighth poll.
        self.assertEqual(quiet.polls(received + width, planned, width), 8)

    def test_no_worker_assignment(self):
        before = list(quiet.points(self.order[2]))
        for cut in self.order[2]:
            cut["tasks"].reverse()
        self.assertEqual(before, list(quiet.points(self.order[2])))
        self.check()
