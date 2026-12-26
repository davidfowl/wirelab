"""Challenge recorded outcomes without relying on real-time scheduling in CI."""
from unittest import TestCase

from .replay import check, replay


class MixedStop(TestCase):
    def setUp(self):
        self.normal, self.report, self.cancel = replay()[:3]

    def reject(self, row, reason):
        with self.assertRaisesRegex(ValueError, reason):
            check(row)

    def test_full_delivery_does_not_prove_success(self):
        self.cancel["lines"][1][0] = "written 2"
        self.reject(self.cancel, "report disagrees")

    def test_sender_success_does_not_prove_full_delivery(self):
        self.report["reads"]["2"]["bytes"] -= 1
        self.reject(self.report, "missing full body")

    def test_eof_before_writer_returns(self):
        read = self.cancel["reads"]["2"]
        read["eof"] = read["last"]
        self.reject(self.cancel, "unordered timestamps")

    def test_unrelated_cancellation(self):
        self.cancel["writers"][1]["cancelled"] = 0
        self.reject(self.cancel, "expected cancelled writer")

    def test_cannot_relabel_controls(self):
        self.report["hold"] = "check"
        self.reject(self.report, "expected cancelled writer")

    def test_restart_required(self):
        self.normal["verdict"]["restart"] = False
        self.reject(self.normal, "portable verdict")

    def test_missed_grace(self):
        self.normal["lines"][2][1] = self.normal["start"] + 1_000_000_001
        self.reject(self.normal, "unordered timestamps")

    def test_first_mismatch_preserved(self):
        self.report["verdict"] = self.normal["verdict"]
        self.reject(self.report, "wrong control outcome")
