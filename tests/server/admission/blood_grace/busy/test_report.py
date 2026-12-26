from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = (report.HERE / "results.jsonl").read_text().splitlines()
        self.header = json.loads(self.lines[0])
        self.rows = list(map(json.loads, self.lines[1:]))
        self.cases = list(report.schedule())

    def rejects(self, idx):
        with self.assertRaises(ValueError):
            report.validate(self.rows[idx], self.cases[idx], self.header)

    def test_capture(self):
        rows = report.replay(report.HERE / "results.jsonl")
        self.assertEqual(len(rows), 68)
        with redirect_stdout(StringIO()):
            self.assertEqual(report.report(rows), 1)

    def test_missing_or_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example"
            for lines in (self.lines[:-1], self.lines + self.lines[-1:]):
                path.write_text("\n".join(lines))
                with self.assertRaises(ValueError):
                    report.replay(path)

    def test_mislabeled_arm(self):
        self.rows[0]["binary"] = self.rows[1]["binary"]
        self.rejects(0)

    def test_cpu_assignment(self):
        self.rows[0]["server_cpu"] = self.rows[0]["client_cpu"][0]
        self.rejects(0)

    def test_wrong_order(self):
        self.rows[0]["apart"] = 1
        self.rejects(0)

    def test_missing_reply(self):
        self.rows[0]["replies"] -= 1
        self.rejects(0)

    def test_plain_retirement(self):
        self.rows[0]["worker"] = self.rows[2]["worker"]
        self.rejects(0)

    def test_selection_too_early(self):
        for i, row in enumerate(self.rows):
            for loss in row["losses"]:
                if len(loss["ns"]) == 9:
                    loss["ns"][7] = loss["ns"][6] + report.floor(row) - 1
                    self.rejects(i)
                    return
        self.fail("missing logged control")

    def test_hidden_starts(self):
        self.rows[2]["worker"]["starts"] = 0
        self.rejects(2)

    def test_whole_prefix(self):
        self.rows[2]["worker"]["before_suffix"] = 1
        self.rejects(2)

    def test_waiter_before_enter(self):
        self.rows[2]["worker"]["enter_ns"] = self.rows[2]["waiter_ns"] + 1
        self.rejects(2)

    def test_impossible_pause(self):
        for launch in (24, 65):
            samples = self.rows[launch-1]["losses"][0]["ns"]
            samples[2] = samples[1] + 1
            self.rejects(launch-1)

    def test_impossible_waiter_start(self):
        self.rows[23]["losses"][0]["ns"][3] = 1
        self.rejects(23)

    def test_missing_retirement_interval(self):
        del self.rows[10]["losses"][0]["ns"][6:]
        self.rejects(10)

    def test_inconsistent_maximum(self):
        self.rows[23]["pause_max_ms"] = 31
        self.rejects(23)

    def test_earlier_sleeps(self):
        i, loss = next((i, loss) for i, row in enumerate(self.rows)
                       for loss in row["losses"] if loss["number"] == 40)
        loss["ns"][:3] = [1, 2, 30_000_002]
        with self.assertRaisesRegex(ValueError, "missing earlier client sleeps"):
            report.validate(self.rows[i], self.cases[i], self.header)
