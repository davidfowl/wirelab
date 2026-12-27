"""Mutation tests use real observations. No server starts here."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from .replay import HERE, evaluate, replay, rows, run


def independent():
    row = next(r for r in rows(HERE/"ack/writers.jsonl") if r["arm"] == "ack" and r["delay"] == 0)
    return row, ("ack", 0, False)


class TestDispatch(TestCase):
    def test_original_failures(self):
        with redirect_stdout(StringIO()):
            missed = replay()
        self.assertIn(("ack", "reverse", "rearm", 15, True), missed)
        self.assertIn(("group", "matrix", ("group", 20, 1), {"late": [8]}), missed)
        self.assertIn(("dispatch", "writers", "dispatch", 0, False), missed)
        self.assertIn(("ack", "isolated_reverse", "ack", 15, False), missed)
        self.assertNotIn(("ack", "isolated_first", "ack", 15, False), missed)
        for arm in ("group", "ack"):
            for name in ("writers", "writers_reverse"):
                for delay in (0, 15):
                    self.assertIn((arm, name, arm, delay, False), missed)

    def test_serial_can_hide_feedback(self):
        row = list(rows(HERE/"dispatch/first.jsonl"))[1]
        result = evaluate(row, ("dispatch", 0, False), False)
        self.assertTrue(result["passed"])
        self.assertGreater(result["dispatch"][-1], 500_000_000)
        row["server_ns"] = 0
        with self.assertRaisesRegex(ValueError, "cost"):
            evaluate(row, ("dispatch", 0, False), False)

    def test_separate_failures(self):
        row, case = independent()
        result = evaluate(row, case, True)
        self.assertEqual(result["announced"], 8)
        self.assertGreaterEqual(max(result["owner"]), run.WINDOW)
        self.assertFalse(result["passed"])
        # Construct a clean clock control, then miss only the arrival,
        # the reuse, or the announced EOF limit. Never edit the archive.
        for req in row["requests"]:
            req[2] = req[1] + 1
        for owner in row["returns"]:
            owner[3] = owner[5] = owner[2] + 1
        for result in row["newcomers"]:
            result[2] = "ok"
        self.assertTrue(evaluate(row, case, True)["passed"])
        row["requests"][0][2] = row["requests"][0][0] + run.WINDOW
        self.assertFalse(evaluate(row, case, True)["passed"])
        row["requests"][0][2] -= 1
        self.assertTrue(evaluate(row, case, True)["passed"])
        row["newcomers"][0][2] = "closed"
        self.assertFalse(evaluate(row, case, True)["passed"])
        row["newcomers"][0][2] = "ok"
        row["returns"][0][5] = row["returns"][0][1] + run.WINDOW
        self.assertFalse(evaluate(row, case, True)["passed"])

    def test_identity_and_clocks(self):
        row, case = independent()
        for wrong in (dict(arm="group"), dict(sha256="f"*64), dict(delay=15)):
            with self.assertRaisesRegex(ValueError, "listener"):
                evaluate(row | wrong, case, True)
        for field in range(4):
            row, case = independent()
            row["returns"][0][field] = 0
            with self.assertRaisesRegex(ValueError, "clock"):
                evaluate(row, case, True)
        row, case = independent()
        row["returns"][0][5] = None
        with self.assertRaisesRegex(ValueError, "announcement"):
            evaluate(row, case, True)
        row, case = independent()
        row["newcomers"].pop()
        with self.assertRaisesRegex(ValueError, "count"):
            evaluate(row, case, True)
