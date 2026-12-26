"""Bounds for the reader are conditional on the counter interpretation."""
import json
from itertools import product
from unittest import TestCase

from .replay import HERE, bounds, process_limit, window


class Window(TestCase):
    def test_small_windows(self):
        for elapsed in range(6):
            for span in range(elapsed + 1):
                parts = list(product(range(elapsed + 1), repeat=2))
                for cpu, wait in parts:
                    valid = [(w, c, w + c) for c, w in parts
                             if c <= cpu and w <= wait and c + w <= span
                             and cpu - c + wait - w <= elapsed - span]
                    expected = None if not valid else tuple(x for charges in zip(*valid)
                                                           for x in (min(charges), max(charges)))
                    self.assertEqual(bounds(elapsed, span, cpu, wait), expected)

    def test_no_forced_attribution(self):
        self.assertEqual(bounds(10, 4, 2, 4), (0, 4, 0, 2, 0, 4))
        self.assertEqual(bounds(10, 4, 2, 8), (2, 4, 0, 2, 4, 4))

    def test_both_clocks(self):
        t = dict(offered=-6, armed=-2, write=0, reply=4, sent=7)
        start = [-4, -3, 20, 7, 10, 30]
        end = [5, 6, 26, 12, 11, 34]
        readings, probe = window(t, [start, end], 6)
        self.assertEqual(probe, 2)
        self.assertIsNone(bounds(*readings[0]))
        self.assertEqual(bounds(*readings[1]), (0, 4, 0, 4, 3, 4))
        for i, value in enumerate([3, 8, 19, 6, 9, 29]):
            bad = end.copy()
            bad[i] = value
            with self.subTest(index=i), self.assertRaises(ValueError):
                window(t, [start, bad], 6)
        with self.assertRaises(ValueError):
            window(t, [start, end])

    def test_process_cpu_includes_gaps(self):
        row = json.loads((HERE / "thread.jsonl").read_text().splitlines()[-1])
        process_limit(row)
        # All measured deltas can fit, but omit work between launches.
        charges = sum(b[5] - a[5] for a, b in row["readerClock"])
        for bad in (1, charges):
            row["clientCpuNs"] = bad
            with self.assertRaisesRegex(ValueError, "process CPU"):
                process_limit(row)
