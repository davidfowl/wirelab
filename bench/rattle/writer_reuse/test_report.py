"""Gate the retained observation and challenge both the time and order checks."""
from copy import deepcopy
from pathlib import Path
import unittest

from .report import load, replay


class TestWriterReuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load(Path(__file__).with_name("results.jsonl"))

    def test_original_misses_remain_visible(self):
        for rows in (self.rows, load(Path(__file__).with_name("independent.jsonl"))):
            self.assertEqual(replay(rows), 4)
            self.assertEqual(sum(r["missed"] for r in rows), 4 * 999)

    def test_altered_clocks(self):
        for i, key, value in (
            (1, "missed", 0), (1, "missed", 998), (1, "unreadable_ns", 999_999_999),
            (1, "due_p99_ns", self.rows[1]["service_p99_ns"]),
            (2, "expiry_from_send_ns", 1_949_999_999),
            (2, "expiry_from_head_ns", 2_700_000_001),
            (2, "still_queued", 0), (2, "recovery_ns", 1_000_000_001),
            (3, "budget", 64 << 20), (3, "pending_tx", 0),
            (2, "verified_ns", self.rows[2]["expiry_from_start_ns"]),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                rows[i][key] = value
                replay(rows)

    def test_missing_observation(self):
        for i, mark in [(1, "recovered"), (2, "stillQueued"), (3, "timeout"), (0, "eof")]:
            with self.subTest(mark=mark), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                rows[i]["events"].remove(mark)
                replay(rows)
