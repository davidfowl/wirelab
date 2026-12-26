import unittest

from .capture import join
from .client import source
from .report import Turn, replay, split, tail


class Matched(unittest.TestCase):
    def test_per_socket_and_global_offset(self):
        # The tightest upper bound comes from the final sweep, while
        # the smallest gap is in warmup. Raw server times include +100.
        requests = ["1337 1 0 1 10 0", "1337 2 1 1 15 50", "1337 3 2 1 9 100"]
        replies = ["1337 3 2 2 9 206", "1337 1 2 2 3 102", "1337 2 3 2 4 155"]
        peers = join(requests, replies)
        windows, width = split(peers, (1, 1, 1))
        self.assertEqual(width, 1)
        self.assertEqual(windows, [[Turn(16, 1, 15, 3, 2, 5, 10, 4, 3)]])
        for bad in (replies[1:], replies + replies[:1], [*replies[:2], "9000 2 3 2 4 155"]):
            with self.assertRaises(ValueError):
                join(requests, bad)

    def test_invalid_phase_or_span(self):
        rows = [[phase, 1, 15, 2, 3, 20, 0] for phase in range(5)]
        for bad in (rows[1:], rows + rows[-1:], rows[:-1], [*rows[:2], rows[3], rows[2], rows[4]]):
            with self.assertRaises(ValueError):
                split([bad], (1, 1, 1, 1, 1))
        for index, value in ((0, True), (1, -1), (2, 0), (3, 13), (6, 11)):
            bad = [row.copy() for row in rows]
            bad[2][index] = value
            with self.assertRaises(ValueError):
                split([bad], (1, 1, 1, 1, 1))
        with self.assertRaises(ValueError):
            split([[row[:-1] + [1] for row in rows]], (1, 1, 1, 1, 1))
        for series in ([], ["[1,4,[]]"]):
            with self.assertRaises(ValueError):
                replay(series)

    def test_slowest_same_turns(self):
        # A long producer completion can overlap client verification.
        # The fast rows dominate the read-to-handler distribution.
        fast = Turn(90, 0, 90, 80, 0, 80, 10, 0, 0)
        a = Turn(110, 10, 100, 5, 5, 10, 90, 120, 80)
        b = Turn(140, 0, 140, 10, 10, 20, 120, 10, 5)
        row = tail([fast] * 198 + [a, b], 5)
        self.assertEqual((row["p99"], row["mean"]), (.09, .125))
        self.assertEqual((row["before_lo"], row["before_hi"]), (34, 38))
        self.assertEqual((row["after_lo"], row["after_hi"]), (46, 50))
        self.assertEqual((row["setup"], row["read_handler"], row["handler_body"]), (4, 6, 6))
        self.assertEqual((row["before_majority"], row["after_majority"], row["overlap"]), (1, 1, 1))

    def test_completion_boundaries(self):
        # 30 <= submission to verification <= 40. Equality is not later.
        turns = [Turn(100, 0, 100, 5, 5, 10, 90, write, 50)
                 for write in (30, 31, 40, 41)] * 25
        row = tail(turns, 10)
        self.assertEqual((row["overlap"], row["possible"]), (25, 75))

    def test_client_keeps_checks(self):
        go = source()
        for marker in ("phase <= windows", "dials.Load() != peers", "unexpected connection close",
                       "the body differs", "unexpected transfer coding", "must(file.Close())"):
            self.assertIn(marker, go)
