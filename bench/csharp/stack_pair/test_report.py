import json
import unittest

from .report import HERE, replay


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))

    def test_complete(self):
        self.assertEqual(len(replay(self.rows)), 48)

    def test_lost_copy(self):
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])

    def test_clock_and_code(self):
        for field, value in [("warm", 1), ("watch", 0), ("dials", 0), ("p99_us", -1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay([dict(self.rows[0], **{field: value}), *self.rows[1:]])
        self.rows[0]["client"]["cpu_ns"] += 1000
        with self.assertRaisesRegex(ValueError, "client"):
            replay(self.rows)
        self.rows[0]["client"]["cpu_ns"] -= 1000
        self.rows[-1]["ids"]["stock"] = self.rows[-1]["ids"]["stack"]
        with self.assertRaisesRegex(ValueError, "build"):
            replay(self.rows)

    def test_consistent_substitution_is_invisible(self):
        for row in self.rows:
            row["ids"]["stack"] = "0" * 64
        self.assertEqual(len(replay(self.rows)), 48)
