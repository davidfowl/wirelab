"""Challenge version selection even when every client receives a 200."""
from io import StringIO
import unittest

from .account import account

OLD = 8101
CANDIDATE = 8102


def log(peer, forward, rollback):
    ports = [OLD, OLD, forward, CANDIDATE, CANDIDATE, rollback, OLD, OLD]
    return [f"{peer}-{seq} {peer + 10} {seq + 1} 127.0.0.1:{port} 200 200 12"
            for seq, port in enumerate(ports)]


class Accounting(unittest.TestCase):
    def setUp(self):
        self.rows = log(0, OLD, CANDIDATE) + log(1, CANDIDATE, CANDIDATE)

    def test_unordered_rows_and_crossings(self):
        self.assertEqual(account(reversed(self.rows), OLD, CANDIDATE, 2, 2),
                         dict(clients_200=16, downstream_connections=2, old=9, candidate=7,
                              forward=dict(old=1, candidate=1), rollback=dict(old=0, candidate=2)))
        result = account(log(0, OLD, OLD), OLD, CANDIDATE, 1, 2)
        self.assertEqual(result["rollback"], dict(old=1, candidate=0))

    def test_marks_come_from_receipts_in_peer_order(self):
        trace = StringIO()
        account(reversed(self.rows), OLD, CANDIDATE, 2, 2, trace=trace)
        sent = [s.strip() for s in trace.getvalue().splitlines() if "sent(" in s]
        self.assertEqual(len(sent), 10)
        self.assertEqual(sent[1], 'sent(2, "old") 1')
        self.assertEqual(sent[6], 'sent(2, "candidate") 1')
        self.assertEqual(sent[8], 'sent(4, "candidate") 3')
        self.assertEqual(sent[9], 'sent(5, "old") 4')

    def reject_change(self, seq, field, value):
        rows = self.rows.copy()
        fields = rows[seq].split()
        fields[field] = value
        rows[seq] = " ".join(fields)
        with self.assertRaises(ValueError):
            account(rows, OLD, CANDIDATE, 2, 2)

    def test_wrong_origin_before_and_after_each_switch(self):
        for seq, port in ((0, CANDIDATE), (1, CANDIDATE), (3, OLD), (4, OLD),
                          (6, CANDIDATE), (7, CANDIDATE)):
            with self.subTest(seq=seq):
                self.reject_change(seq, 3, f"127.0.0.1:{port}")

    def test_missing_duplicate_and_unknown_probes(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            account(self.rows[:-1], OLD, CANDIDATE, 2, 2)
        # Keep the total unchanged and both copies individually valid.
        with self.assertRaisesRegex(ValueError, "duplicate"):
            account(self.rows[:-1] + self.rows[:1], OLD, CANDIDATE, 2, 2)
        for probe in ("2-0", "0-8", "-"):
            with self.subTest(probe=probe):
                self.reject_change(0, 0, probe)

    def test_reconnect_or_wrong_request_number(self):
        self.reject_change(3, 1, "12")
        self.reject_change(6, 2, "1")

    def test_shared_connection(self):
        rows = [row.replace(" 11 ", " 10 ") for row in self.rows]
        with self.assertRaisesRegex(ValueError, "shared"):
            account(rows, OLD, CANDIDATE, 2, 2)

    def test_retry_masked_by_success(self):
        self.rows[2] = "0-2 10 3 127.0.0.1:8101, 127.0.0.1:8102 502, 200 200 12"
        with self.assertRaisesRegex(ValueError, "multiple upstream"):
            account(self.rows, OLD, CANDIDATE, 2, 2)

    def test_one_known_upstream_and_complete_reply_even_during_switch(self):
        for field, value in ((3, "127.0.0.1:8103"), (3, "127.0.0.2:8101"), (3, "-"),
                             (4, "502"), (4, "502,200"), (5, "500"), (6, "11")):
            with self.subTest(field=field, value=value):
                self.reject_change(2, field, value)

    def test_need_traffic_and_distinct_origins(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            account(self.rows, OLD, OLD, 2, 2)
        for peers, count in ((0, 2), (2, 0)):
            with self.subTest(peers=peers, count=count), self.assertRaisesRegex(ValueError, "positive"):
                account([], OLD, CANDIDATE, peers, count)
