import unittest

from . import report


class IdleTests(unittest.TestCase):
    def setUp(self):
        self.rows = report.read(report.HERE / "heap.jsonl")
        self.busy = next(r for r in self.rows if r["peers"] == 1000)

    def test_archive(self):
        report.check_counts(self.rows)
        report.check_trials(report.read(report.HERE / "timing.jsonl"))

    def test_spare_stream_is_not_a_peer(self):
        self.rows[0]["idle"]["emptyReads"] += 1
        with self.assertRaisesRegex(ValueError, "idle reads"):
            report.check_counts(self.rows)

    def test_missing_wait(self):
        self.busy["idle"]["emptyReads"] -= 1
        with self.assertRaisesRegex(ValueError, "idle reads"):
            report.check_counts(self.rows)

    def test_missing_residual(self):
        del self.busy["idle"]["groups"]["other"]
        with self.assertRaisesRegex(ValueError, "heap total"):
            report.check_counts(self.rows)

    def test_skip_caller(self):
        next(f for f in self.busy["frames"] if f["Name"] == "Fill")["Next"] = "Serve"
        with self.assertRaisesRegex(ValueError, "wait chain"):
            report.check_counts(self.rows)

    def test_understate_cost(self):
        slot = next(f for f in self.rows[1]["frames"] if f["Name"] == "ConnectionSlot")
        slot["Size"] -= 8
        with self.assertRaisesRegex(ValueError, "slot size"):
            report.check_counts(self.rows)

    def test_queued_accept(self):
        self.busy["accepts"]["eventArgs"]["pending"] += 1
        with self.assertRaisesRegex(ValueError, "pending accepts"):
            report.check_counts(self.rows)

    def test_mismatched_control(self):
        rows = report.read(report.HERE / "timing.jsonl")
        rows[2]["build"] = rows[1]["build"]
        with self.assertRaisesRegex(ValueError, "binary"):
            report.check_trials(rows)
