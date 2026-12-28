"""Keep deliberate stalls visible and require progress at the exact boundary."""
from copy import deepcopy
from pathlib import Path
import unittest

from . import budget, report


class TestReplyBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = report.load(Path(__file__).with_name("budget.jsonl"))

    def test_boundary(self):
        self.assertEqual(budget.replay(self.rows), 8)

    def test_ignored_override(self):
        rows = deepcopy(self.rows)
        # Keep the exact-fit configuration but replay the fallback's stall.
        rows[3] = dict(rows[0], pending_bytes=65545)
        with self.assertRaisesRegex(ValueError, "unexpected worker progress"):
            budget.replay(rows)

    def test_omitted_framing(self):
        rows = deepcopy(self.rows)
        rows[2] = dict(rows[3], pending_bytes=65544)
        with self.assertRaisesRegex(ValueError, "unexpected worker progress"):
            budget.replay(rows)

    def test_wrong_request_limit_or_workers(self):
        for key, value in (("workers", 2), ("budget", 65545)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                rows[3][key] = value
                budget.replay(rows)
