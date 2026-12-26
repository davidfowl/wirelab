import unittest

from .capture import join
from .report import measured, percentile, replay, summarize


class TimingTests(unittest.TestCase):
    def test_socket_and_ordinal(self):
        clients = ["4 2 1 1 8", "5 1 0 1 8", "4 1 0 2 7"]
        servers = ["5 1 6 1 5", "4 1 3 2 7", "4 2 4 2 4"]
        self.assertEqual(join(clients, servers), [
            [[0, 2, 7, 3, 2, 7], [1, 1, 8, 4, 2, 4]], [[0, 1, 8, 6, 1, 5]]])
        for a, b in ((clients, servers[:-1]), (clients, servers * 2),
                     (clients * 2, servers), (clients[:1], servers[-1:]),
                     (clients, ["6 1 6 1 5"] + servers[1:])):
            with self.assertRaises(ValueError):
                join(a, b)

    def test_late_continuation(self):
        group = [[p, 2, 7, 3, 2, 10] for p in (0, 1, 2)]
        self.assertEqual(measured([group], (1, 1, 1)), [(9, 2, 7, 3, 2, 5, 2, 10)])
        for bad in (group[:-1], group + group[-1:], group[::-1],
                    [[0, 2, 4, 3, 2, 10]] + group[1:],
                    group[:2] + [[2, 2, 7, -1, 2, 10]]):
            with self.assertRaises(ValueError):
                measured([bad], (1, 1, 1))

    def test_tail_uses_same_requests(self):
        turns = [(10, 0, 10, 5, 4, 9, 1, 1)] * 99 + [(100, 1, 99, 1, 1, 2, 97, 101)]
        self.assertEqual(percentile([row[0] for row in turns], 99), 10)
        result = summarize(turns)
        self.assertEqual(result["share"], 2)
        self.assertEqual(result["majority"], 0)
        self.assertEqual(result["overlap"], 1)

    def test_launch_order(self):
        for lines in ([], ['[1,"repeat",[]]']):
            with self.assertRaises(ValueError):
                replay(lines)
