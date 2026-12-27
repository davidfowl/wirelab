"""Controls on observed first-byte times. No network or host timing needed."""
from unittest import TestCase

from .replay import HERE, MS, independent, previous, receipts, rows, run


def sample():
    return next(iter(rows(HERE/"clock.jsonl")))


class Budget(TestCase):
    def test_anchor(self):
        # Fixed baseline. The second owner finished last, while only
        # new arrivals seven and eight breached their deadline.
        data = rows(previous.HERE/"ack/isolated_reverse.jsonl")
        row = next(r for r in data if r["arm"] == "ack" and r["delay"] == 15)
        got = independent(row, ("ack", 15), False)
        self.assertEqual([i+1 for i, t in enumerate(got["arrival"]) if t >= run.WINDOW], [7, 8])
        self.assertLess(max(got["dispatch"]), 3*MS)
        self.assertEqual(max(got["owner"]), got["owner"][1])
        self.assertLess(max(got["owner"]), run.WINDOW)

    def test_missing_or_misplaced_receipt(self):
        row = sample()
        row["stamps"][8][2] = row["requests"][0][2] + 1
        with self.assertRaisesRegex(ValueError, "first byte"):
            receipts(row)
        row = sample()
        row["stamps"].pop()
        with self.assertRaises(ValueError):
            receipts(row)

    def test_provenance(self):
        row = sample()
        with self.assertRaisesRegex(ValueError, "capture mode"):
            independent(row, ("ack", 0), False)
        with self.assertRaisesRegex(ValueError, "listener"):
            independent(row, ("fifo", 0), True)
        row["server_ns"] = 0
        with self.assertRaisesRegex(ValueError, "cost"):
            independent(row, ("ack", 0), True)

    def test_on_time_first_byte_cannot_pass_late_verification(self):
        row = sample()
        before, sent, _ = row["requests"][0]
        end = before + run.WINDOW
        row["requests"][0][2] = end
        row["stamps"][8] = [sent, sent, end]
        # Keep the independent second-GET clock valid if the synthetic
        # verification moves beyond the last real reply.
        for start in row["newcomers"] + [x for x in row["originals"] if x]:
            start[0] += run.WINDOW
            start[1] += run.WINDOW
        got = independent(row, ("ack", 0), True)
        self.assertEqual(got["receipts"][8], (end-sent, end-sent, 0))
        self.assertEqual(got["arrival"][0], run.WINDOW)
        self.assertFalse(got["passed"])

    def test_packet_before_send_returns(self):
        row = sample()
        before, sent, _ = row["requests"][0]
        row["stamps"][8] = [before, before, sent]
        self.assertEqual(receipts(row)[8][0], run.WINDOW)

    def test_reverse_misses_precede_verification(self):
        row = list(rows(HERE/"clock_reverse.jsonl"))[2]
        got = independent(row, ("fifo", 0), True)
        self.assertFalse(got["passed"])
        self.assertEqual((got["announced"], got["reused"]), (6, 6))
        self.assertEqual([i for i, (_, best, _) in enumerate(got["receipts"][8:], 1)
                          if best <= 0], [7, 8])
        self.assertLess(max(got["dispatch"]), MS)
        self.assertGreater(got["receipts"][12][2], 0)
        # Simulate a slow verifier alone. The deadline still fails
        # but now the early first byte does not establish a late reply.
        for i in (6, 7):
            sent = row["requests"][i][1]
            row["stamps"][8+i][:2] = [sent, sent]
        changed = independent(row, ("fifo", 0), True)
        self.assertTrue(all(lo > 0 for lo, _, _ in changed["receipts"][8:]))
        self.assertFalse(changed["passed"])

    def test_all_archived_outcomes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from .replay import replay

        with redirect_stdout(StringIO()):
            misses = replay()
        self.assertEqual(misses, [
            ("plain", "ack", 0), ("plain_reverse", "ack", 15),
            ("clock", "ack", 15), ("clock_reverse", "fifo", 0),
            ("fifo", "first", "rearm", 0, False),
            ("fifo", "first", "rearm", 15, False),
            ("fifo", "reverse", "rearm", 15, False),
            ("fifo", "reverse", "rearm", 0, False),
            ("fifo", "matrix", ("fifo", 20, 1), {"late": [8]}),
        ])
