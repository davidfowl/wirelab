import unittest

from .capture import join
from .report import Turn, measured, percentile, replay, summarize


class TimingTests(unittest.TestCase):
    def test_socket_and_ordinal(self):
        clients = ["4 2 1 1 8 23", "5 1 0 1 8 42", "4 1 0 2 7 10"]
        servers = ["5 1 6 1 5 142", "4 1 3 2 7 111", "4 2 4 2 4 125"]
        self.assertEqual(join(clients, servers), [
            [[0, 2, 7, 3, 2, 7, 1], [1, 1, 8, 4, 2, 4, 2]], [[0, 1, 8, 6, 1, 5, 0]]])
        for a, b in ((clients, servers[:-1]), (clients, servers * 2),
                     (clients * 2, servers), (clients[:1], servers[-1:]),
                     (clients, ["6 1 6 1 5 142"] + servers[1:])):
            with self.assertRaises(ValueError):
                join(a, b)

    def test_late_continuation(self):
        group = [[p, 2, 7, 3, 2, 10] for p in (0, 1, 2)]
        self.assertEqual(measured([group], (1, 1, 1)), ([Turn(9, 2, 7, 3, 2, 5, 2, 10)], None))
        for bad in (group[:-1], group + group[-1:], group[::-1],
                    [[0, 2, 4, 3, 2, 10]] + group[1:],
                    group[:2] + [[2, 2, 7, -1, 2, 10]]):
            with self.assertRaises(ValueError):
                measured([bad], (1, 1, 1))

    def test_tail_uses_same_requests(self):
        turns = [Turn(10, 0, 10, 5, 4, 9, 1, 1)] * 99 + [Turn(100, 1, 99, 1, 1, 2, 97, 101)]
        self.assertEqual(percentile([row[0] for row in turns], 99), 10)
        result = summarize(turns)
        self.assertEqual(result["share"], 2)
        self.assertEqual(result["majority"], 0)
        self.assertEqual(result["overlap"], 1)

    def test_common_offset(self):
        # Warmup supplies the minimum gap. The sweep limits the unknown
        # baseline to 2. The measured turn took 60..62 to read and 33..35
        # after submission. No individual leg is assumed to be zero.
        group = [[0, 0, 12, 3, 2, 1, 0], [1, 0, 100, 3, 2, 2, 60], [2, 0, 10, 3, 2, 3, 3]]
        turns, width = measured([group], (1, 1, 1), split=True)
        result = summarize(turns * 100, width)
        self.assertEqual(width, 2)
        self.assertEqual((result["to_read_lo"], result["to_read_hi"]), (60, 62))
        self.assertEqual((result["from_write_lo"], result["from_write_hi"]), (33, 35))
        for phase, gap in ((0, 1), (2, 6)):
            bad = [row.copy() for row in group]
            bad[phase][-1] = gap
            with self.assertRaises(ValueError):
                measured([bad], (1, 1, 1), split=True)

    def test_launch_order(self):
        for lines in ([], ['[1,"repeat",[]]']):
            with self.assertRaises(ValueError):
                replay(lines)
