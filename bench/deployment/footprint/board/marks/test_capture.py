"""Synthetic paired clocks. Client order differs from server accept order."""
from unittest import TestCase
from unittest.mock import patch

from . import capture


def shift(group, delta):
    return [[a, b, c, *(t + delta for t in marks)] for a, b, c, *marks in group]


class PairedClocks(TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(capture, PEERS=2, WAVES=2))
        self.enterContext(patch.object(capture.pace.clocks, "INTERVAL_NS", 10))
        self.trace = dict(ports=[17, 9], waves=[[[6, 10, 13], [1, 4, 10]],
                                               [[19, 21, 25], [17, 19, 23]]])
        self.rows = [
            [9, 1, 2, 3, 4, 102, 103, 110, 111, 118, 120, 122, 125, 130, 131, 132, 133],
            [17, 5, 6, 7, 8, 108, 109, 112, 118, 120, 121, 124, 125, 134, 135, 136, 137],
        ]

    def test_join_skips_warmup_and_reuse(self):
        expected = [[[6, 10, 13, 108, 109, 112, 118], [1, 4, 10, 102, 103, 110, 111]],
                    [[19, 21, 25, 120, 121, 124, 125], [17, 19, 23, 118, 120, 122, 125]]]
        self.assertEqual(capture.join(self.trace, self.rows), expected)
        self.assertEqual(capture.join(self.trace, self.rows[::-1]), expected)

    def test_incomplete_or_mismatched(self):
        a, b = self.rows
        for ports in ([17], [17, 17], [17, 42]):
            with self.subTest(ports=ports), self.assertRaises(ValueError):
                capture.join(dict(self.trace, ports=ports), self.rows)
        for port in (0, 65536, True):
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "client identity"):
                capture.join(dict(self.trace, ports=[17, port]), [[port, *a[1:]], b])
        for rows in ([a], [a, b, a], [a, b[:-1]], [a, b + [138]],
                     [a, [17, 0, *b[2:]]], [a, [*b[:9], 117, *b[10:]]]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                capture.join(self.trace, rows)
        self.trace["waves"][1].pop()
        with self.assertRaises(ValueError):
            capture.join(self.trace, self.rows)

    def test_send_return_does_not_constrain_check(self):
        first, second = capture.join(self.trace, self.rows)
        # The client checks at 13 + (100 or 101), before send returns at 118.
        self.assertEqual(capture.bounds(first), (100, 101))
        self.assertEqual(capture.bounds(second), (99, 101))
        with self.assertRaises(ValueError):
            capture.bounds([[6, 10, 13, 108, 109, 116, 118]])

    def test_intersection(self):
        first, second = capture.join(self.trace, self.rows)
        # Each wave alone is possible. A shared endpoint is sufficient.
        self.assertEqual(capture.compact([first, shift(second, 2)])["offsets"], [[-1, 0], [0, 2]])
        with self.assertRaisesRegex(ValueError, "no common clock offset"):
            capture.compact([first, shift(second, 3)])

    def test_compact_relative_to_original_deadlines(self):
        groups = capture.join(self.trace, self.rows)
        # Sent exactly at the target counts as waiting, checked at it does
        # not. A write still in progress (21 > 20) is excluded as well.
        expected = dict(offsets=[[0, 1], [-1, 1]],
                        waiting=[[[-4, 0, 3, -2, -1, 2, 8]], [[-3, -1, 3, -2, 0, 2, 5]]])
        for delta in (0, 10**15):
            self.assertEqual(capture.compact([shift(g, delta) for g in groups]), expected)
