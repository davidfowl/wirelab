from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from . import capture, reduce, replay, report


class Join(TestCase):
    def setUp(self):
        # Two peers issue one timed GET between warmup and final reuse.
        # Their sends start in reverse client order. The first client's
        # status and check both precede the server's return stamp.
        self.raw = dict(ports=[1, 2], waves=[[[10, 11, 17], [1, 3, 19]]],
                        status_ns=[[16, 18]])
        self.row = dict(sample_times=[100, 102, 110, 132, 133, 134], wall_ns=20)
        self.stamps = [3, 40, 44, 1, 70, 71, 2, 80, 81,
                       2, 115, 116, 1, 123, 131, 2, 140, 141, 1, 150, 151]

    def join(self):
        with patch.multiple(capture, PEERS=2, WAVES=1):
            capture.join(self.row, self.raw, self.stamps)

    def test_match_by_peer(self):
        self.join()
        self.assertEqual(self.row["origin"], [0, 2])
        self.assertEqual(self.row["records"], [[(10, 13, 21, 16, 17), (1, 5, 6, 18, 19)]])

    def test_reversed_peers_exclude_every_origin(self):
        self.raw["ports"].reverse()
        self.assertRaisesRegex(ValueError, "incompatible clocks", self.join)

    def test_duplicate(self):
        self.raw["ports"] = [1, 1]
        self.assertRaisesRegex(ValueError, "client identity", self.join)

    def test_missing_send(self):
        del self.stamps[-3:]
        self.assertRaisesRegex(ValueError, "send count", self.join)

    def test_status_before_write_returns(self):
        self.raw["status_ns"][0][0] = 9
        self.assertRaisesRegex(ValueError, "client ordering", self.join)

    def test_intermediate_state_can_differ_from_both_extremes(self):
        # Deadline 10. At origins 0, 2 and 4 the server has respectively
        # yet to send, started sending and returned from the send.
        item = (3, 11, 13, 17, 19)
        states = [reduce.state(reduce.flags(t, 10, item)) for t in (0, 2, 4)]
        self.assertEqual(states, ["waiting", "sending", "returned"])


class Trial(TestCase):
    def setUp(self):
        self.rows = report.previous.read(report.ARCHIVE)

    def test_original_counts(self):
        stats = sum((report.summary(r) for r in self.rows), Counter())
        self.assertEqual(stats, dict(checked=1093500, dispatch=42776, waiting=2166,
                                     sending=9, returned=13544, uncertain=5))
        self.assertEqual(sum(len(r["reversals"]) for r in self.rows), 42)
        self.assertEqual(sum(r["possible"] for r in self.rows), 905)
        self.assertEqual(replay.TRACE.read_text(), replay.render(self.rows, True))

    def test_reversal_must_be_certain(self):
        row = next(r for r in self.rows if r["reversals"])
        _, item = row["reversals"][0]
        item[2] = row["origin"][1] + item[4]
        self.assertRaisesRegex(ValueError, "definite reversal", report.summary, row)

    def test_duplicate_reversal(self):
        row = next(r for r in self.rows if len(r["reversals"]) > 1)
        row["reversals"][1] = row["reversals"][0]
        self.assertRaisesRegex(ValueError, "indistinguishable reversal", report.summary, row)

    def test_changed_bucket_size(self):
        row = self.rows[0]
        row["groups"][0][0][0] += 1
        self.assertRaisesRegex(ValueError, "wave size", report.summary, row)

    def test_send_must_follow_client_start(self):
        row = self.rows[0]
        low = row["groups"][0][0][1]
        low[1] = row["origin"][1] + low[0] - 1
        self.assertRaisesRegex(ValueError, "inconsistent exchange", report.summary, row)
