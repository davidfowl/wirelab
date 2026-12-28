import json
import unittest

from .report import HERE, replay


class Census(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "frames.jsonl").read_text().splitlines()))

    def test_both_orders(self):
        self.assertEqual(replay(self.rows), [])
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])

    def test_bypass_step(self):
        calls = self.rows[3]["frames"]
        next(f for f in calls if f["Name"] == "RequestLine")["Next"] = "Session"
        with self.assertRaisesRegex(ValueError, "continuation chain"):
            replay(self.rows)

    def test_nonempty_idle_read_fails_target(self):
        idle = self.rows[2]
        idle["waits"].update(empty=999, positiveIdle=1)
        idle["buffers"]["wire"].update(count=1, count8192=1, bytes=8216)
        self.assertEqual(replay(self.rows), [(1, "step", 1)])
