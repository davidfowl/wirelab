import unittest
from unittest.mock import patch

from bench.scale.active import run as active
from . import clocks

STEP = clocks.INTERVAL_NS


def trace():
    # On time, one ns over, then a late release with a short catch-up.
    gates = [0, STEP, 2*STEP + 1000]
    return dict(released_ns=gates, wall_ns=3*STEP + 1000,
                waves=[[(g, g, g + 1000), (g, g, end)]
                       for g, end in zip(gates, (STEP, 2*STEP + 1, 2*STEP + 3000))])


def summary(data):
    return active.summarize(data, 2, 3) | clocks.summarize(data, 2, 3)


@patch.object(clocks, "PEERS", 2)
@patch.object(clocks, "WAVES", 3)
class Clocks(unittest.TestCase):
    def test_deadlines(self):
        data = trace()
        row = summary(data)
        self.assertEqual(row["release_lag_ns"], [0, 0, 1000])
        self.assertEqual(row["release_us"], [1, 50000, 50000])
        self.assertEqual(row["scheduled_us"], [2, 50000, 50000])
        self.assertEqual(clocks.check(row), 1)
        data["waves"][-1][-1] = (2*STEP + 1000, 2*STEP + 1000, 3*STEP + 1)
        self.assertEqual(clocks.check(summary(data)), 2)

    def test_late_gates_survive_multiple_intervals(self):
        data = trace()
        g = 5 * STEP
        data.update(wall_ns=g + 2000)
        data["released_ns"][-1] = g
        data["waves"][-1] = [(g, g, g+1000), (g, g, g+2000)]
        row = summary(data)
        self.assertEqual(row["scheduled_us"][-1], 150002)
        self.assertEqual(clocks.check(row), 2)

    def test_early_release(self):
        data = trace()
        data["released_ns"][-1] = 2*STEP - 1
        with self.assertRaisesRegex(ValueError, "early gate"):
            clocks.summarize(data, 2, 3)

    def test_invalid_archive(self):
        row = summary(trace())
        for change in (dict(checked=5), dict(release_lag_ns=[0, 0]),
                       dict(release_lag_ns=[0, 0, -1]), dict(release_lag_ns=[0, 0, 0]),
                       dict(wall_ns=2*STEP + 2999), dict(scheduled_us=[1, 2, 3]),
                       dict(scheduled_us=[4, 50000, 50000]), dict(release_us=[3, 50000, 50000]),
                       dict(scheduled_us=[float("nan"), 50000, 50000])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                clocks.check(row | change)
