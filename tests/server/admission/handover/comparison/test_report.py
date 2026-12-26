"""The comparison must not silently lose trials or clients during reporting."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .report import check, read


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = Path(__file__).with_name("trials.jsonl").read_text().splitlines()

    def test_matrix(self):
        self.assertEqual(len(read(self.lines)), 48)

    def test_missing_or_repeated_launch(self):
        for lines in (self.lines[1:], self.lines + self.lines[:1]):
            with self.assertRaises(ValueError):
                read(lines)

    def test_one_outcome_per_attempt(self):
        for key in ("fresh_empty", "reuse_partial", "fresh_pending", "refused"):
            row = json.loads(self.lines[0])
            row["counts"][key] = row["counts"].get(key, 0) + 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                check(row)

    def test_zero_reply_client_cannot_disappear(self):
        row = next(r for r in map(json.loads, self.lines) if None in r["first_ms"])
        i = row["first_ms"].index(None)
        missing = deepcopy(row)
        missing["first_ms"].pop(i)
        missing["completed"].pop(i)
        with self.assertRaises(ValueError):
            check(missing)
        row["first_ms"][i] = 1
        with self.assertRaises(ValueError):
            check(row)

    def test_pending_has_no_inferred_loss(self):
        row = next(r for r in map(json.loads, self.lines) if r["counts"].get("fresh_pending"))
        row["counts"]["fresh_pending"] -= 1
        with self.assertRaises(ValueError):
            check(row)
