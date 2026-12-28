"""A red control must not conceal a new failure in the candidate."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import active, admission

HERE = Path(__file__).parent


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = (HERE / "admission.jsonl").read_text().splitlines()

    def test_only_delayed_controls_fail(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(admission.replay(self.lines), 1)
        for row in map(json.loads, self.lines):
            if row["arm"] == "control" and row["delay_ms"]:
                self.assertEqual((row["closed"], row["reused"]), ([0, 511], 511))
                with self.assertRaisesRegex(ValueError, "extra retirement"):
                    admission.check(row)
            else:
                admission.check(row)

    def test_unspent_credit(self):
        row = json.loads(self.lines[3])
        mark = next(m for m in row["marks"] if m[2] == "keeper")
        mark[3] = 16
        with self.assertRaisesRegex(ValueError, "staging"):
            admission.check(row)

    def test_early_expiry(self):
        row = json.loads(self.lines[3])
        claimed = next(m[1] for m in row["marks"] if m[2] == "claim")
        next(m for m in row["marks"] if m[2] == "expired")[1] = claimed
        with self.assertRaisesRegex(ValueError, "premature"):
            admission.check(row)

    def test_deadline_boundary(self):
        row = json.loads(self.lines[3])
        row["stamps"][0][-1] = 1_000_000_000
        with self.assertRaisesRegex(ValueError, "deadline"):
            admission.check(row)

    def test_late_move(self):
        row = json.loads(self.lines[5])
        row["marks"].append([4, 1234567890, "return", 0, 0, 1])
        with self.assertRaisesRegex(ValueError, "paused"):
            admission.check(row)

    def test_owner_before_count(self):
        row = json.loads(self.lines[-1])
        row["closed"][-1] = 65
        with self.assertRaisesRegex(ValueError, "wrong set"):
            admission.check(row)

    def test_forward_controls(self):
        rows = (HERE / "forward.jsonl").read_text().splitlines()
        with self.assertRaisesRegex(ValueError, "order"):
            active.read(rows, True)
        with self.assertRaises(ValueError):
            active.read(rows[:-1], False)
        first = json.loads(rows[0])
        first["sha256"] = admission.PINS["guard"]
        with self.assertRaisesRegex(ValueError, "binary"):
            active.read([json.dumps(first), *rows[1:]], False)
        first = json.loads(rows[0])
        first["result"]["checked"] -= 1
        with self.assertRaisesRegex(ValueError, "missing replies"):
            active.read([json.dumps(first), *rows[1:]], False)

    def test_return_must_refund_borrowed_credit(self):
        row = json.loads(self.lines[3])
        mark = next(m for m in row["marks"] if m[2] == "refund")
        mark[-1] = 1
        with self.assertRaisesRegex(ValueError, "refund"):
            admission.check(row)

    def test_repeat_ownership(self):
        rows = (HERE / "admission-repeat.jsonl").read_text().splitlines()
        with redirect_stdout(StringIO()) as report:
            self.assertEqual(admission.replay(rows), 1)
        bad = [line.split()[:4] for line in report.getvalue().splitlines() if "extra retirement" in line]
        self.assertEqual(bad, [["control", "1", "1", str(delay)] for delay in (350, 10000)])
        for row in map(json.loads, rows):
            if row["arm"] == "guard" or not row["delay_ms"]:
                admission.check(row)

    def test_repeat_order(self):
        with (HERE / "forward.jsonl").open() as stream:
            forward = active.read(stream, False)
        with (HERE / "reverse.jsonl").open() as stream:
            reverse = active.read(stream, True)
        with redirect_stdout(StringIO()):
            active.compare(forward, reverse)
        with self.assertRaisesRegex(ValueError, "block order"):
            active.ratios(forward, 1000, "guard4", "Hyper", reverse=forward)
