from pathlib import Path
import subprocess
import unittest

from . import replay

HERE = Path(__file__).parent


class BatchTests(unittest.TestCase):
    def test_measurements(self):
        (rows, turns), (repeat, wide) = replay.review(HERE)
        self.assertEqual(len(wide), 8)
        self.assertEqual(len(repeat), 48)
        for name, total in (("current", 1024), ("refill", 468), ("wide", 468)):
            selected = [r for r in repeat if r["policy"] == name]
            self.assertEqual(sum(r["waiting"] for r in selected), 468)
            self.assertEqual(sum(len(r["closed"]) for r in selected), total)
        self.assertEqual([closed for _, _, closed, _ in wide], [1, 2, 1, 1, 32, 33, 64, 1])
        self.assertEqual(len(turns), 10)
        self.assertEqual(len(rows), 78)
        for name, total in (("current", 1074), ("bounded", 1074), ("refill", 484)):
            selected = [r for r in rows if r["policy"] == name]
            self.assertEqual(sum(r["waiting"] for r in selected), 484)
            self.assertEqual(sum(len(r["closed"]) for r in selected), total)
            single = [len(r["closed"]) for r in selected if r["slots"] == 512 and r["waiting"] == 1]
            self.assertEqual(single, [1, 1] if name == "refill" else [64, 64])

    def test_no_credit_for_new_socket(self):
        row = replay.read(HERE / "runs.jsonl")[0]
        row["reused"] -= 1
        with self.assertRaisesRegex(ValueError, "missing survivor"):
            replay.sockets(row, 8, 1)

    def test_closed_younger_peer(self):
        row = replay.read(HERE / "runs.jsonl")[0]
        row["closed"] = [1]
        with self.assertRaisesRegex(ValueError, "wrong set"):
            replay.sockets(row, 8, 1)

    def test_deadline_includes_connect(self):
        row = replay.read(HERE / "runs.jsonl")[0]
        row["stamps"][0][2] = row["stamps"][0][0] + 1_000_000_000
        with self.assertRaisesRegex(ValueError, "deadline"):
            replay.sockets(row, 8, 1)

    def test_vacancy_not_filled(self):
        row = replay.read(HERE / "turns.jsonl")[-1]
        row["turns"][0]["filled"][0] = 0
        with self.assertRaisesRegex(ValueError, "vacancy"):
            list(replay.turns(row))

    def test_lean_rejects_an_extra_close(self):
        with self.assertRaises(subprocess.CalledProcessError) as error:
            replay.lean([(512, 1, 2, 32)])
        self.assertIn("closed 2, expected 1", error.exception.stderr)

    def test_wrong_ceiling(self):
        with self.assertRaisesRegex(ValueError, "budget disagrees"):
            replay.lean([(512, 1, 1, 32)], limit=64)

    def test_missing_last_turn(self):
        row = replay.read(HERE / "turns.jsonl")[-1]
        row["turns"].pop()
        with self.assertRaisesRegex(ValueError, "counts differ"):
            list(replay.turns(row))
