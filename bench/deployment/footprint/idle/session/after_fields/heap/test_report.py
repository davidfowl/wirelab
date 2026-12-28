import json
import unittest

from .report import HERE, replay


class Census(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "frames.jsonl").read_text().splitlines()))

    def test_orders_and_idle_target(self):
        self.assertEqual(replay(self.rows), [(2, "step", 2)])
        idle = self.rows[2]
        idle["waits"].update(empty=999, positiveIdle=1)
        idle["buffers"]["wire"].update(count=1, count8192=1, bytes=8216)
        self.assertIn((1, "step", 1), replay(self.rows))
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])

    def test_early_helper(self):
        calls = self.rows[3]["frames"]
        next(f for f in calls if f["Name"] == "RequestLine")["Next"] = "FinishExchange"
        with self.assertRaisesRegex(ValueError, "continuation chain"):
            replay(self.rows)
