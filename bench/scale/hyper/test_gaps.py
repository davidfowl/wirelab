import csv
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from . import gaps


class GapTests(unittest.TestCase):
    def test_direction_threshold_and_rounds(self):
        samples = {"Hyper": [100] * 5, "Rattle": [109] * 5, "C#": [110, 110, 110, 99, 99],
                   "Blood": [90, 90, 90, 90, 200]}
        rates = {row[0]: row[1:] for row in gaps.compare("replies/s", samples)}
        self.assertEqual(rates["Blood"], (90, "C#", 110, 4, 9))
        self.assertEqual(rates["Rattle"][-1], "")
        samples["Blood"] = [100] * 5
        costs = {row[0]: row[1:] for row in gaps.compare("cpu-us", samples)}
        self.assertEqual(costs["C#"], (110, "Hyper", 100, 3, 295))
        self.assertEqual(costs["Rattle"][-1], "")
        self.assertEqual(costs["Blood"][-1], "")

    def test_zero_counters(self):
        samples = {"Blood": [0] * 5, "C#": [1] * 5, "Rattle": [0] * 5}
        self.assertEqual({r[0]: r[-1] for r in gaps.compare("cpu-quiet-ms/s", samples)},
                         {"Blood": "", "C#": 295, "Rattle": ""})

    def test_partial_series_cannot_win(self):
        rows = {(n, 100, name): {"status": "ok"} for n in gaps.ROUNDS for name in gaps.WITH_HYPER}
        rows[4, 100, "Hyper"] = {"status": "wave failed", "round": 4}
        with patch.object(gaps, "series", return_value=[("active", [100], rows)]):
            with self.assertRaisesRegex(ValueError, "Hyper round 4: wave failed"):
                gaps.write(None, io.StringIO())

    def test_complete_archive(self):
        out = io.StringIO()
        gaps.write(Path(__file__).parent / "results", out)
        rows = list(csv.DictReader(out.getvalue().splitlines()))
        keys = {(r["suite"], r["case"], r["metric"], r["server"]) for r in rows}
        # 7 metrics per active or request case, 10 per idle case,
        # two empty counters and three recovery measurements at 100.
        self.assertEqual(len(keys), 3 * (7 * (2 + 9) + 10 * 3 + 2 + 3))
        self.assertEqual(len(keys), len(rows))
