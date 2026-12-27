"""Retain failed starts and distinguish what aggregate observations can decide."""
from copy import deepcopy
from unittest import TestCase

from . import replay, waits


class History(TestCase):
    def setUp(self):
        self.attempts, self.rows, self.cuts = replay.load(replay.HERE / "first")

    def results(self):
        return replay.trials(self.attempts, self.rows, self.cuts, replay.PINS, False)

    def test_worst_sample_changes(self):
        # Subtracting all later incremental AnonHugePages from the worst
        # reading alone would miss period two, where there were none.
        cuts = self.cuts[6:9]
        self.assertEqual(list(replay.gaps(cuts)), [(2608, 2880, 0, 0), (2608, 4908, 0, 2048)])
        result = self.results()[2]
        self.assertEqual((result["needed"], result["residual"]), (2040, 12))
        self.assertEqual(replay.deficit(100, 110, 40, 0), (0, 0))
        self.assertEqual(replay.deficit(100, 111, 40, 0), (1, 1))

    def test_archived_misses(self):
        reverse = replay.load(replay.HERE / "review")
        orders = [self.results(), replay.trials(*reverse, replay.PINS, True)]
        for order, misses, peak in zip(orders, (["fixed", "mixed"], ["partial", "mixed"]),
                                      (54444, 54620), strict=True):
            combined = [row for row in order if row["build"] == "both"]
            self.assertEqual([r["work"] for r in combined if r["needed"]], misses)
            self.assertEqual([r["work"] for r in combined if r["misses"]], misses)
            self.assertEqual(combined[-1]["high"], peak)

    def test_missing_miss(self):
        self.attempts[2]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.results()

    def test_sampled_peak(self):
        self.attempts[9]["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            self.results()

    def test_progress_or_partial_grants(self):
        for key, value in (("free_during", 1), ("prefix_bytes", 7), ("free", 0),
                           ("steady_min", 0), ("driver_ns", 0), ("threads", 65)):
            rows = deepcopy(self.rows)
            next(r for r in rows if r["work"] == "partial" and r["build"] == "both")[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.trials(self.attempts, rows, self.cuts, replay.PINS, False)

    def test_mismatched_scans(self):
        self.cuts[1]["quiet_kib"] -= 4
        with self.assertRaisesRegex(ValueError, "quiet sample identity"):
            self.results()

    def test_tasks(self):
        # A different assignment of all reader positions within a process
        # passes. No worker number or stack ownership follows from this.
        before = self.results()
        for cut in self.cuts[:3]:
            cut["tasks"].reverse()
        self.assertEqual(self.results(), before)
        task = next(i for i, t in enumerate(self.cuts[0]["tasks"]) if t[0] > 0)
        self.cuts[1]["tasks"][task][0] = 0
        with self.assertRaisesRegex(ValueError, "task counter regression"):
            self.results()

    def test_wrong_build(self):
        for trial in self.attempts:
            if trial["build"] == "both":
                trial["sha256"] = "1" * 64
        with self.assertRaisesRegex(ValueError, "wrong builds"):
            self.results()


class Timer(TestCase):
    def setUp(self):
        self.shared, self.single, self.pair = replay.records(replay.HERE / "waits.jsonl")
        self.digest = replay.PINS["both"]

    def test_guard(self):
        log, = self.single["logs"]
        index = log.index(["wait", 500, 0])
        log.insert(index + 1, ["munmap", 4718592])
        with self.assertRaisesRegex(ValueError, "last worker unmapped"):
            waits.check(self.single, "both", 1, self.digest)

    def test_missing_release(self):
        for log in self.pair["logs"]:
            log[:] = [event for event in log if event != ["munmap", 4718592]]
        with self.assertRaisesRegex(ValueError, "one full unmap"):
            waits.check(self.pair, "both", 2, self.digest)

    def test_repeated_timeout(self):
        with self.assertRaisesRegex(ValueError, "timer repeated"):
            waits.releases([["wait", -1, 1], ["wait", 500, 0], ["wait", 500, 0], ["wait", -1, 1]])

    def test_timer_in_control(self):
        self.shared["logs"][0].insert(1, ["wait", 500, 1])
        with self.assertRaisesRegex(ValueError, "timer in ordinary"):
            waits.check(self.shared, "shared", 2, replay.PINS["shared"])
