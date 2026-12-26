import json
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from .bridge import compare, projection
from .report import HERE, MS, check, replay


class OverlapTests(unittest.TestCase):
    def setUp(self):
        self.file = HERE / "results.jsonl"
        self.rows = replay(self.file)
        self.ranked = self.rows[2]

    def test_projection(self):
        doubles = [r for r in self.rows if len(r["closed"]) > 1]
        self.assertEqual(len(doubles), 4)
        for row in doubles:
            self.assertEqual(projection(row), [(150, "silent"), (300, "answered")])

    def test_missing_witness(self):
        with self.assertRaisesRegex(ValueError, "no live"):
            compare([self.rows[0]], [])

    def test_reverse_choice(self):
        with self.assertRaisesRegex(ValueError, "different order"):
            compare(self.rows, [(150, set()), (150, {"answered"}), (300, {"answered", "silent"})])

    def test_stale_policy(self):
        self.ranked["arm"] = "due"
        with self.assertRaises(ValueError):
            check(self.ranked)

    def test_missing_close(self):
        self.ranked["closed"] = [7]
        with self.assertRaises(ValueError):
            check(self.ranked)

    def test_hold_boundary(self):
        marks = {}
        for i, event in enumerate(self.ranked["events"]):
            ns, worker, kind, value = event.split()
            if kind == "selected":
                marks[worker] = int(ns)
            if kind == "retire":
                for delta in (0, -1):
                    end = marks[worker] + 500 * MS + delta
                    self.ranked["events"][i] = f"{end} {worker} retire {value}"
                    if delta == 0:
                        check(self.ranked)
                    else:
                        with self.assertRaises(ValueError):
                            check(self.ranked)
                return
        self.fail("no retirement")

    def test_incomplete_prefix(self):
        self.ranked["events"] = [s.replace(" read 1", " read 2") for s in self.ranked["events"]]
        with self.assertRaises(ValueError):
            check(self.ranked)

    def test_binary_and_schedule(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "run")
            lines = self.file.read_text().splitlines()
            wrong = dict(self.rows[0], binary=self.ranked["binary"])
            for changed in (lines[:-1], lines+[lines[-1]], [lines[0], json.dumps(wrong)]+lines[2:]):
                path.write_text("\n".join(changed))
                with self.assertRaises(ValueError):
                    replay(path)
