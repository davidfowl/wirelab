import unittest

from . import send
from .receive import pair, validate, windows


class ReceiveTests(unittest.TestCase):
    def test_two_peers_share_the_same_offset(self):
        # The smallest raw gap (-98) is in warmup on the first socket.
        # The tightest slack comes from the final sweep on the second.
        client = ["11 1 0 1 20 1000 5", "11 2 1 1 20 1100 8", "11 3 2 1 20 1200 5",
                  "12 1 0 1 20 1000 5", "12 2 1 1 20 1100 5", "12 3 2 1 17 1200 5"]
        server = [f"{port} {n} 3 4 6 {resume} 30 2" for port, stamps in
                  ((11, [902, 1004, 1105]), (12, [905, 1005, 1109]))
                  for n, resume in enumerate(stamps, 1)]
        peers = pair(reversed(client), server)
        zero, tight, measured = windows(peers, (2, 2, 2))
        self.assertEqual(zero, peers[0][0])
        self.assertEqual(tight, peers[1][-1])
        self.assertEqual(validate(tight), 1)
        self.assertEqual(measured, [[[1, 1, 20, 8, 30, 2, 3, 4, 2],
                                     [1, 1, 20, 5, 30, 2, 3, 4, 3]]])
        for a, b in (([], []), (client, server[:-1]), (client + client[:1], server),
                     (client[1:], server[1:]), (client, server + server[:1])):
            with self.assertRaises(ValueError):
                pair(a, b)

    def test_phase_order_and_normalization(self):
        rows = [[i, 1, 20, 5, 30, 2, 3, 4, 0] for i in range(5)]
        counts = (1, 1, 1, 1, 1)
        self.assertEqual(windows([rows], counts)[2], [[row] for row in rows[1:-1]])
        for bad in (rows[1:], rows[:-1], rows + rows[-1:], rows[:1] + rows[2:],
                    [rows[0], rows[2], rows[1], *rows[3:]], [r[:-1] + [1] for r in rows]):
            with self.assertRaises(ValueError):
                windows([bad], counts)

    def test_nesting(self):
        # Read can start before the exchange. Write can overlap server work.
        row = [1, 1, 20, 20, 30, 2, 3, 4, 11]
        self.assertEqual(validate(row), 0)
        for index, value in ((0, True), (1, -1), (3, 21), (5, 3), (6, 4), (7, 5), (8, 12)):
            with self.assertRaises(ValueError):
                validate(row[:index] + [value] + row[index + 1:])
        for bad in (row[:-1], [0] * 9):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_sweep_controls_bracket_the_write(self):
        control = send.source(control=True)
        sleep = "time.Sleep(25 * time.Millisecond)"
        self.assertNotIn(sleep, send.source())
        self.assertIn("phase == windows+1 && s.port == low, phase == windows+1 && s.port == high", control)
        before, middle, after = control.split(sleep)
        self.assertIn("sent := time.Now()", before)
        self.assertIn("if before {", before)
        self.assertIn("c.peer.Write(request)", middle)
        self.assertIn("if after {", middle)
        self.assertIn("written := time.Since(sent).Nanoseconds()", after)
        self.assertIn("r.exchange, r.sent, r.write)", after)


class SplitTests(unittest.TestCase):
    def test_all_orders(self):
        from .intervals import parts
        for write in range(8):
            for read in range(8):
                for gap in range(8):
                    row = [1, 0, 20, write, read, 0, 0, 0, gap]
                    for x in range(5):
                        end = gap + x
                        # Enumerate integer ticks, independently of the
                        # endpoint subtraction used by the report.
                        during = sum(t < write for t in range(end))
                        after = sum(t >= write for t in range(end))
                        overlap = sum(t >= write and t >= end - read for t in range(end))
                        self.assertEqual(parts(row, x), (during, after, overlap))

    def test_strict_order_and_boundary_exclusion(self):
        from .intervals import K, summarize
        # A resume between ticks 7 and 10. A write at either endpoint
        # tests strict ordering. The final row is outside the top 1%.
        rows = [[1, 0, 20, w, 11, 0, 0, 0, 7] for w in (7, 8, 10, 11)] * (K // 4)
        result = summarize(rows + [[1, 0, 10, 10, 5, 0, 0, 0, 0]], 3)
        self.assertEqual((result["early_lo"], result["early_hi"]), (K // 4, 3 * K // 4))
        self.assertEqual(result["started"], K)
        self.assertEqual(result["p99_us"], .01)

    def test_body_submission_before_write_stamp(self):
        from .intervals import K, summarize
        # Resume at 2..5 and submit after 1+3+2 more ticks, at 8..11.
        rows = [[1, 0, 20, w, 11, 1, 3, 2, 2] for w in (8, 9, 11, 12)] * (K // 4)
        result = summarize(rows + [rows[-1]], 3)
        self.assertEqual(result["early_lo"], K)
        self.assertEqual((result["body_lo"], result["body_hi"]), (K // 4, 3 * K // 4))

    def test_compact_archive(self):
        import gzip
        import json
        from pathlib import Path
        from .intervals import replay
        with gzip.open(Path(__file__).with_name("receive.jsonl.gz"), "rt") as stream:
            lines = list(stream)
        self.assertEqual(len(replay(lines)), 36)
        for bad in (lines[:-1], lines + lines[-1:], lines[::-1]):
            with self.assertRaises(ValueError):
                replay(bad)
        for field in ("gap", "count", "phase", "order"):
            row = json.loads(lines[0])
            group = row[4][0]
            if field == "gap":
                row[2][-1] = 1
            elif field == "count":
                group.pop()
            elif field == "phase":
                group[0][0] = 2
            else:
                group[-1][1] += 10**12
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay([json.dumps(row), *lines[1:]])
