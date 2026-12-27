"""Check the recorded procedures, including a real one-byte build change."""
from copy import deepcopy
import unittest

from .report import archive, check, check_trial, diagnostic
from .run import END, LEADS, PARTS, TARGET, store


class AfterReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = archive()

    def test_capture(self):
        check(self.data)

    def test_same_pipeline(self):
        self.assertEqual([len(x) for x in PARTS], [65] + [1]*32 + [64])
        pad = b"X-Pad: " + b"".join(PARTS).split(b"X-Pad: ")[1] + b"\r\n"
        self.assertEqual(b"".join(PARTS) + END, store.request(b"GET", b"/next", more=pad)
                         + store.request(b"GET", b"/last"))
        self.assertEqual(LEADS["below"], LEADS["at"][:-1])

    def test_live_mutation(self):
        # All four altered runs served the requested bodies. Only the
        # exact threshold distinguishes these two policies here.
        for row in self.data["shift"]:
            if row["lead"] == "at":
                with self.assertRaisesRegex(ValueError, "no wait"):
                    diagnostic(row)
            else:
                diagnostic(row)

    def test_impossible_wait(self):
        row = deepcopy(self.data["trace"][0])
        row["events"][0][1:4] = [1, 1, 1]
        with self.assertRaisesRegex(ValueError, "below threshold"):
            diagnostic(row)

    def test_missing_probe(self):
        row = deepcopy(self.data["shared"][0])
        row["intervals"].pop()
        with self.assertRaisesRegex(ValueError, "reply count"):
            check_trial(row, "shared")

    def test_exact_deadline(self):
        row = deepcopy(self.data["apart"][0])
        row["intervals"][1][1] = TARGET
        with self.assertRaisesRegex(ValueError, "later probe"):
            check_trial(row, "apart")

    def test_fanout_hidden_in_server_time(self):
        row = deepcopy(self.data["shared"][0])
        row["batches"][0][0] = 1
        with self.assertRaisesRegex(ValueError, "batch time"):
            check_trial(row, "shared")

    def test_counted_twice(self):
        row = deepcopy(self.data["apart"][0])
        row["interval_cpu"] = row["cpu"]
        with self.assertRaisesRegex(ValueError, "server CPU"):
            check_trial(row, "apart")

    def test_setup_overlaps(self):
        row = deepcopy(self.data["setup"][0])
        row["dials"][0] = row["setup"]
        with self.assertRaisesRegex(ValueError, "individual socket clocks"):
            check_trial(row, "setup")

    def test_control_substitution(self):
        data = deepcopy(self.data)
        original, other, repeat, _ = data["shared"][:4]
        self.assertEqual(original["binary"], repeat["binary"])
        repeat["binary"] = other["binary"]
        with self.assertRaisesRegex(ValueError, "mismatched binary"):
            check(data)

    def test_trace_in_timing(self):
        row = deepcopy(self.data["shared"][0])
        row["events"] = []
        with self.assertRaisesRegex(ValueError, "instrumentation"):
            check_trial(row, "shared")
