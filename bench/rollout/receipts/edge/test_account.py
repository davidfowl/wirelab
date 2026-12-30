"""Offline controls for the edge log, application receipts and retirement order."""
from io import StringIO
from pathlib import Path
import unittest

from .account import CLIENTS, SWAPS, reconcile, recordings, replay


class Saved(unittest.TestCase):
    def test_vigil_marks_match_all_saved_receipts(self):
        trace = Path(__file__).resolve().parents[4] / "spec/vigil/traces/receipt_switch.trace"
        self.assertEqual(recordings(), trace.read_text())


class EdgeLog(unittest.TestCase):
    def setUp(self):
        self.ports = (8101, 8102)
        self.requests = {"1": (0, 1, "GET", 0, 5), "25": (0, 2, "POST", 1, 9),
                         "f2": ("f2", 1, "GET", 2, 6)}
        self.lines = ["1 11 1 GET 127.0.0.1:8101 200 200 5",
                      "25 11 2 POST 127.0.0.1:8102 200 200 9",
                      "f2 12 1 GET 127.0.0.1:8101 200 200 6"]

    def test_unordered_attempts(self):
        self.assertEqual(reconcile(reversed(self.lines), self.requests, self.ports), 2)

    def test_retry_hidden_by_success(self):
        self.lines[1] = "25 11 2 POST 127.0.0.1:8101, 127.0.0.1:8102 502, 200 200 9"
        with self.assertRaisesRegex(ValueError, "one upstream attempt"):
            reconcile(self.lines, self.requests, self.ports)

    def test_success_on_wrong_connection_or_route(self):
        for old, new, reason in (("11", "13", "reconnect"), ("8102", "8101", "wrong origin"),
                                 ("POST", "GET", "sequence or method"), ("25 ", "1 ", "duplicate")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                lines = self.lines.copy()
                lines[1] = lines[1].replace(old, new)
                reconcile(lines, self.requests, self.ports)


class Rollout(unittest.TestCase):
    def setUp(self):
        # Each peer starts with GET, POST, GET, then sends POST, GET per generation.
        # The POST sequence numbers are 1, 3, 5, ... and every peer has a unique ID.
        self.rows = []
        for index in range(SWAPS + 1):
            switch = 100_000 + index * 1_200_000
            seq = 2 * index + 1
            prior = seq if index else 0
            count = 2 if index else 3
            overlap = {role: dict(rssKiB=4096, threads=8, descriptors=32)
                       for role in ("serving", "retiring")} if index else {}
            self.rows.append(dict(
                version="on"[index % 2], drained=True, ready=switch - 10_000, switch=switch,
                fresh=switch + 1000, witness=[switch + 60_000 + i for i in range(CLIENTS)],
                stop=switch + 1_270_000, exit=switch + 1_280_000, overlap=overlap,
                sent=[prior] * CLIENTS, done=[prior] * CLIENTS, counts=[count] * CLIENTS,
                posts=list(range(seq * CLIENTS + 1, (seq + 1) * CLIENTS + 1)), calls=count * CLIENTS + 2))
        self.result = dict(generations=self.rows, connections=CLIENTS + SWAPS + 1,
                           attempts=(3 + 2 * SWAPS) * CLIENTS + SWAPS + 1)

    def test_replacements_and_rollbacks(self):
        trace = StringIO()
        self.assertEqual(replay(self.result, trace),
                         dict(replies=1053, posts=504, first_gets=45))
        self.assertEqual(trace.getvalue().count("  retired 4"), SWAPS)

    def test_repeated_receipt_with_unchanged_total(self):
        posts = self.rows[1]["posts"]
        posts[0] = posts[1]
        with self.assertRaisesRegex(ValueError, "application receipts"):
            replay(self.result)

    def test_missing_receipt(self):
        self.rows[1]["posts"].pop()
        with self.assertRaisesRegex(ValueError, "application receipts"):
            replay(self.result)

    def test_receipts_cannot_move_between_two_runs_of_the_same_version(self):
        first, second = self.rows[0]["posts"], self.rows[2]["posts"]
        first[0], second[0] = second[0], first[0]
        with self.assertRaisesRegex(ValueError, "application receipts"):
            replay(self.result)

    def test_crossing_post_does_not_witness_new_traffic(self):
        # The sole POST was already in flight at the switch. Only the GET started later.
        self.rows[1]["sent"][0] += 1
        with self.assertRaisesRegex(ValueError, "no new POST"):
            replay(self.result)

    def test_one_late_peer_prevents_retirement(self):
        self.rows[1]["witness"][-1] = self.rows[0]["stop"] + 1
        with self.assertRaisesRegex(ValueError, "early retirement"):
            replay(self.result)

    def test_incompatible_version_tag(self):
        self.rows[2]["version"] = "n"
        with self.assertRaisesRegex(ValueError, "wrong version"):
            replay(self.result)

    def test_reply_tagged_old_after_switch(self):
        self.rows[1]["sent"][0] -= 1
        self.rows[1]["done"][0] -= 1
        with self.assertRaisesRegex(ValueError, "stale route"):
            replay(self.result)
