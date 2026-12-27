"""Retain the original limits and exercise the projection's blind spot."""
from copy import deepcopy
from unittest import TestCase

from . import measure, probe, replay


class Widths(TestCase):
    @staticmethod
    def trial(arm, kind="fixed", length=16384):
        wire, expected, head = probe.pair(kind, length, {length: 0})
        cap = probe.ARMS[arm]
        calls = [[cap, head]] + [[cap, 4096] for _ in range(length // 4096)]
        remaining = len(wire) - length - head
        calls.append([cap, remaining])
        return [[kind, length, calls]], [(kind, length, wire, expected, head)]

    def test_ambiguous_same_width(self):
        rows, cases = self.trial("eight", "many")
        self.assertEqual(len(list(replay.projection(8192, rows, cases))), 6)
        # The first 8192 offer would be too early on a 4096 reader.
        with self.assertRaisesRegex(ValueError, "payload interval"):
            list(replay.projection(4096, rows, cases))

    def test_direct_control(self):
        rows, cases = self.trial("four")
        rows[0][2][3][0] = 8192
        self.assertEqual(len(list(replay.projection(4096, rows, cases))), 6)
        for kind, index in (("fixed", 2), ("fixed", 4), ("many", 3)):
            changed, cases = self.trial("four", kind)
            changed[0][2][index][0] = 8192
            with self.subTest(mode=kind, index=index), self.assertRaisesRegex(ValueError, "payload interval"):
                list(replay.projection(4096, changed, cases))

    def test_missing_read(self):
        rows, cases = self.trial("four")
        rows[0][2].pop()
        with self.assertRaisesRegex(ValueError, "incomplete pair"):
            list(replay.projection(4096, rows, cases))

    def test_changed_read(self):
        rows, cases = self.trial("four")
        rows[0][2][1][1] = 4097
        with self.assertRaisesRegex(ValueError, "read width"):
            list(replay.projection(4096, rows, cases))


class Native(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hashes, cls.counts = replay.verify()
        cls.attempts, cls.samples = measure.data(probe.HERE / "work")

    def test_coverage(self):
        self.assertEqual(len(self.hashes), 2)
        for arm, total in self.counts.items():
            self.assertEqual(total["pairs"], 52)
            self.assertEqual(total["bytes"], 13882612)
            self.assertGreater(total["distinct"], 0)
            limit = (100 - 1) // 2
            for kind in total["reads"]:
                self.assertLessEqual(sum(name == kind for name, _ in probe.plan()), limit)

    def test_credit(self):
        measure.verify_credit(probe.HERE, self.hashes)

    def test_archived_controls(self):
        for field, value in (("driver_ns", 0), ("free", 0), ("steady_min", 0), ("threads", 9)):
            samples = deepcopy(self.samples)
            samples[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                measure.verify(self.attempts, samples, self.hashes)
        with self.assertRaisesRegex(ValueError, "changed executable"):
            measure.verify(self.attempts, self.samples, dict(zip(probe.ARMS, reversed(self.hashes.values()))))

    def test_missing_partial(self):
        rows = deepcopy(self.samples)
        next(r for r in rows if r["work"] == "partial")["prefix_bytes"] = 7
        with self.assertRaisesRegex(ValueError, "partial grants"):
            measure.verify(self.attempts, rows, self.hashes)

    def test_missing_growth_miss(self):
        attempts = deepcopy(self.attempts)
        next(r for r in attempts if r["work"] == "partial")["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            measure.verify(attempts, self.samples, self.hashes)

    def test_original_order(self):
        self.assertEqual(measure.ORDER, ("eight", "four", "four", "eight"))
        trials = measure.verify(self.attempts, self.samples, self.hashes)
        self.assertEqual(len(trials), 12)
        self.assertEqual([r["served"] for r in trials[:8]], [144]*8)
        self.assertEqual([r["misses"] for r in trials[:8]], [0, 0, 0, 1, 1, 1, 1, 1])
        self.assertEqual(sum(r["errors"] for r in trials), 0)
        self.assertEqual([r["misses"] for r in trials[8:]], [2]*4)
        self.assertEqual([r["over"] for r in trials], [0]*8 + [1]*4)
        self.assertEqual(sum(r["served"] for r in trials), 68809)

    def test_independent_tiny_order(self):
        rows = measure.verify(*measure.data(probe.HERE / "repeat"), self.hashes, repeat=True)
        self.assertEqual([r["build"] for r in rows], ["eight", "four", "four", "eight",
                                                       "four", "eight", "eight", "four"])
        self.assertEqual(sum(r["served"] for r in rows), 1152)
        self.assertFalse(any(r["errors"] or r["over"] for r in rows))
