"""Negative controls for the traces at the final idle receive."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import unittest

from . import prefixes, turns

HERE = Path(__file__).resolve().parent


class IdleEvidence(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "prefixes.jsonl").read_text().splitlines()))
        self.quota = json.loads((HERE / "turns.json").read_text())
        self.enterContext(redirect_stdout(io.StringIO()))

    def check_prefixes(self):
        prefixes.replay(map(json.dumps, self.rows))

    def check_turns(self):
        turns.replay(self.quota, self.rows[0]["sha256"])

    def test_retained(self):
        self.check_prefixes()
        self.check_turns()

    def test_duplicate_cut(self):
        self.rows[2] = self.rows[1]
        with self.assertRaisesRegex(ValueError, "prefix schedule"):
            self.check_prefixes()

    def test_impossible_width(self):
        self.rows[-1]["received"] = 2
        with self.assertRaisesRegex(ValueError, "prefix read"):
            self.check_prefixes()

    def test_overlapping_clocks(self):
        row = self.rows[1]
        row["waiter_ns"] = row["selection_ns"] + row["second_idle_ns"] - 1
        with self.assertRaisesRegex(ValueError, "admission times"):
            self.check_prefixes()

    def test_impossible_age(self):
        self.rows[1]["idle_ns"] = 1 << 64
        with self.assertRaisesRegex(ValueError, "admission times"):
            self.check_prefixes()
        self.quota["turns"][0][1] = 1 << 64
        with self.assertRaisesRegex(ValueError, "idle turn"):
            self.check_turns()

    def test_wrong_quota(self):
        for index in (-1, -2):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "idle turn"):
                self.quota["turns"][index][2] = index != -1
                try:
                    self.check_turns()
                finally:
                    self.quota["turns"][index][2] = index == -1

    def test_omitted_waits(self):
        self.quota["waiter_ns"] = sum(t[1] for t in self.quota["turns"][1:]) - 1
        with self.assertRaisesRegex(ValueError, "too short"):
            self.check_turns()
