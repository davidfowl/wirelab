"""Controls for the original shared-CPU and isolated stop episodes."""
from collections import Counter
import json
from pathlib import Path
import unittest

from .replay import audit

HERE = Path(__file__).parent


def read(name="trials"):
    return [json.loads(line) for line in (HERE / (name + ".jsonl")).read_text().splitlines()]


class PlacementTests(unittest.TestCase):
    def test_complete_series(self):
        groups = audit(read())
        counts = {s: Counter(v for _, v in g) for s, g in groups.items()}
        self.assertEqual(counts, {
            "idle": {"passed": 8},
            "client": {"passed": 5, "late": 2, "inconclusive": 1},
            "server": {"passed": 5, "order 3": 2, "partial 3": 1},
        })
        for name in ("separate", "review"):
            isolated = audit(read(name), separate=True)
            self.assertEqual([v for _, v in isolated["separate"]], ["passed"] * 16)
            self.assertEqual([v for _, v in isolated["idle"]], ["passed"] * 8)

    def test_placement(self):
        rows = read()
        with self.assertRaises(ValueError):
            audit(rows[:-1])
        with self.assertRaisesRegex(ValueError, "compiler placement"):
            audit(read("separate"))
        rows[2]["affinity"] = rows[3]["affinity"]
        with self.assertRaisesRegex(ValueError, "wrong affinity"):
            audit(rows)

    def test_active_compilers(self):
        rows = read()
        for key in rows[2]["compiler_ticks"]:
            if int(key) % 2:
                rows[2]["compiler_ticks"][key] = 0
        with self.assertRaisesRegex(ValueError, "compiler progress"):
            audit(rows)

    def test_missing_clocks(self):
        rows = read()
        rows[9]["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "missing trace"):
            audit(rows)

    def test_scheduler_bound(self):
        rows = read()
        a, b = rows[2]["client"]["2"]
        b[2] = a[2] + b[0] - a[0] + 1
        with self.assertRaisesRegex(ValueError, "queue interval"):
            audit(rows)

    def test_full_body_interrupted(self):
        rows = read()
        for i in (3, 14):
            r = rows[i]
            self.assertEqual(r["reads"]["3"]["bytes"], 16 * 1024 * 1024)
            self.assertEqual(r["writers"][2]["sent"], 1)
            self.assertEqual(r["writers"][2]["written"], 0)
            r["writers"][2]["written"] = 1
            with self.assertRaisesRegex(ValueError, "disagrees with task"):
                audit(rows)
            r["writers"][2]["written"] = 0

    def test_impossible_cpu(self):
        rows = read("separate")
        rows[-1]["client"]["3"][1][1] += 10_000_000_000
        with self.assertRaisesRegex(ValueError, "trial duration"):
            audit(rows, separate=True)
