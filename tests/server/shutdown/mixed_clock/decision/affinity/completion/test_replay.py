"""Challenge the connection between the joined results and the new markers."""
import json
from pathlib import Path
import unittest

from .replay import check, replay

HERE = Path(__file__).parent


def load(name):
    return list(map(json.loads, (HERE / name).read_text().splitlines()))


class Probe(unittest.TestCase):
    def setUp(self):
        self.controls = load("controls.jsonl")
        self.row = self.controls[0]
        self.second = self.row["completion"]["2"]

    def test_controls(self):
        self.assertEqual(len(replay(self.controls, forced=True)), 5)

    def test_wrong_gc(self):
        self.row["gc"] = 0
        with self.assertRaisesRegex(ValueError, "collector"):
            check(self.row)

    def test_early_release(self):
        self.second["clearing"] = self.second["resetEnd"] - 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.row)

    def test_disposal_before_clear(self):
        self.second["disposing"] = self.second["clearing"] - 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.row)

    def test_premature_completion(self):
        self.second["atExit"] = 5
        with self.assertRaisesRegex(ValueError, "inside SendAsync"):
            check(self.row)

    def test_conflicting_samples(self):
        # A pending sample after the adapter already observed completion.
        self.second["atDispose"] = 1
        with self.assertRaisesRegex(ValueError, "no possible publication"):
            check(self.row)

    def test_fictitious_reset(self):
        row = self.controls[1]
        row["completion"]["2"]["resetStart"] = row["decision"]["checked"]
        with self.assertRaisesRegex(ValueError, "reset on failed"):
            check(row)

    def test_early_cleanup_does_not_fix_publication(self):
        row = self.controls[-1]
        check(row)
        row["completion"]["2"]["atDispose"] = 5
        with self.assertRaisesRegex(ValueError, "forced cleanup"):
            check(row)

    def test_consistent_shift_is_invisible(self):
        before = check(self.row)
        self.second["resetStart"] += 1
        self.assertEqual(check(self.row), before)

    def test_native(self):
        for name in ("native.jsonl", "review.jsonl"):
            with self.subTest(name=name):
                self.assertEqual(len(replay(load(name))), 8)

    def test_stalled_compiler(self):
        data = load("native.jsonl")
        read = next(r for r in data if r["phase"] == "during")["portable"]["2"]
        read["after"]["blood"] = read["before"]["blood"]
        with self.assertRaisesRegex(ValueError, "no compiler progress"):
            replay(data)

    def test_reversed_client_wait(self):
        data = load("native.jsonl")
        begin, end = data[0]["client"]["2"]
        end[2] = begin[2] - 1
        with self.assertRaisesRegex(ValueError, "scheduler counter"):
            replay(data)
