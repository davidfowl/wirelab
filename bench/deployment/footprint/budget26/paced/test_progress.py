"""Classify client observations without starting a listener."""
import unittest

from .run import INTERVAL_NS, bucket, progress


class Progress(unittest.TestCase):
    def test_deadline_includes_ties(self):
        # Before release, before write, in Write, awaiting validation, checked.
        for deadline, expected in enumerate(range(5), start=9):
            with self.subTest(deadline=deadline):
                self.assertEqual(bucket(deadline, 10, 11, 12, 13), expected)
        self.assertEqual(bucket(10, 10, 10, 10, 10), 4)

    def test_unreleased_wave(self):
        gate = INTERVAL_NS + 1
        trace = dict(released_ns=[gate], waves=[[(gate, gate, gate + 1),
                                                (gate + 1, gate + 2, gate + 3)]])
        # Both missed the gate. Neither is charged to its predecessor.
        self.assertEqual(progress(trace, lanes=1), [[2, 0, 0, 0, 0, 0]])

    def test_serial_predecessor_is_two_positions_back(self):
        d = INTERVAL_NS
        # 0 finished in time for 2. Only 3 was blocked, by 1.
        group = [(1, 2, d), (2, 3, d + 1),
                 (d + 2, d + 3, d + 4), (d + 1, d + 2, d + 3)]
        self.assertEqual(progress(dict(released_ns=[0], waves=[group]), lanes=2),
                         [[0, 2, 0, 1, 1, 1]])

    def test_rebasing_hides_miss(self):
        d = INTERVAL_NS
        gate = d + 3
        second = (gate, gate + 1, 2 * d + 1)
        trace = dict(released_ns=[0, gate], waves=[[(1, d + 1, gate)], [second]])
        self.assertEqual(progress(trace, lanes=1),
                         [[0, 0, 1, 0, 0, 0], [0, 0, 0, 1, 0, 0]])
        self.assertEqual(bucket(gate + d, gate, *second), 4)

    def test_invalid_clock_order(self):
        for stamps in ((0, 2, 3), (2, 1, 3), (1, 3, 2)):
            with self.subTest(stamps=stamps), self.assertRaises(ValueError):
                progress(dict(released_ns=[1], waves=[[stamps]]), lanes=1)
