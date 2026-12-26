"""Mutation controls for wave timing and the saved trial accounting."""
import json
import unittest

from .report import check, read
from .run import WAVES, quantiles, summarize


def trace():
    return dict(wall_ns=12_000, released_ns=[0, 6000],
                waves=[[[100, 200, 3000], [1500, 1600, 4000]],
                       [[6500, 7000, 9000], [8500, 9000, 11000]]])


def trial():
    return dict(server="Go", clients=100, round=1, status="ok", checked=100*WAVES,
                idle_kib=23, warm_kib=30, samples_kib=[45], end_kib=41, cpu_ns=222,
                wall_ns=WAVES*1100, wave_ns=[1000]*WAVES, peak_waiters=[90]*WAVES,
                dispatch_us=[.1, .2, .3], write_us=[.1, .2, .3],
                exchange_us=[.4, .5, .7], release_us=[.5, .7, 1.])


class Timing(unittest.TestCase):
    def test_client_and_exchange_are_separate(self):
        result = summarize(trace(), 2, 2)
        self.assertEqual(result["checked"], 4)
        self.assertEqual(result["peak_waiters"], [2, 1])  # tie at 9000
        self.assertEqual(result["wave_ns"], [4000, 5000])
        self.assertEqual(result["dispatch_us"], [.5, 2.5, 2.5])
        self.assertEqual(result["exchange_us"], [2.5, 2.9, 2.9])
        self.assertEqual(result["release_us"], [3, 5, 5])
        self.assertEqual(quantiles(range(1000, 101000, 1000)), [50, 99, 100])

    def test_no_partial_or_overlapping_waves(self):
        for change in ({"released_ns": [0, 3999]}, {"waves": trace()["waves"][:1]},
                       {"wall_ns": 10999}, {"released_ns": [0]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                summarize(dict(trace(), **change), 2, 2)
        for broken in ([[10, 20, 30]], [[1, 0, 10], [1, 2, 3]], [[1, 5, 4], [1, 2, 3]]):
            sample = trace()
            sample["waves"][0] = broken
            with self.assertRaises(ValueError):
                summarize(sample, 2, 2)

    def test_summary(self):
        row = trial()
        check(row)
        for key, value in (("checked", 1999), ("peak_waiters", [101]*WAVES), ("wave_ns", [1]),
                           ("end_kib", 0), ("cpu_ns", -1), ("wall_ns", 1), ("samples_kib", [0]),
                           ("release_us", [.5, .7, .9]), ("dispatch_us", [.4, 1, 1.1]),
                           ("write_us", [.1, .3, .2]), ("status", "wave failed")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(dict(row, **{key: value}))

    def test_wave_bounds(self):
        row = dict(trial(), wave_ns=[800]*(WAVES - 1) + [1000])
        check(row)
        with self.assertRaisesRegex(ValueError, "wave bound"):
            check(dict(row, release_us=[1., 1., 1.]))
        with self.assertRaisesRegex(ValueError, "post-write"):
            check(dict(row, peak_waiters=[0]*WAVES))

    def test_no_missing_repeats(self):
        line = json.dumps(trial())
        lines = [line, json.dumps(dict(trial(), round=2))]
        self.assertEqual(len(read(lines, 2, ["Go"], [100])), 2)
        for bad in (lines[:1], [line, line], lines[::-1], lines+[line]):
            with self.assertRaises(ValueError):
                read(bad, 2, ["Go"], [100])

    def test_cannot_hide_failures_as_unsupported(self):
        row = dict(server="Blood", clients=1000, round=1, status="worker limit")
        check(row)
        with self.assertRaises(ValueError):
            check(dict(row, clients=100))
        with self.assertRaises(ValueError):
            check(dict(row, server="Rattle"))
        check(dict(row, server="Rattle", status="wave failed"))
