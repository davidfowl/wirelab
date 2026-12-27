"""Controls for the matched public-library capture and clock checker."""
from collections import Counter
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from .capture import SERVERS, schedule
from .replay import HERE, load, verify


class Held(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables, cls.status = load(HERE / "runs")

    def test_each_position_once_per_framing(self):
        for work in ("fixed", "chunks"):
            names = [name for name, w in schedule() if w == work]
            for i in range(3):
                self.assertEqual(Counter(names[i::3]), Counter(SERVERS))

    def test_archived(self):
        results, lines = verify(self.tables, self.status)
        self.assertEqual(len(lines), 162)
        self.assertEqual(sum(len(row["timed"]) for row in results), 3240)
        self.assertTrue(all(len(line.split()) == 52 for line in lines))

    def test_coverage(self):
        latest = max(g["complete"] for g in self.tables["gets"][:20])
        release = self.tables["windows"][0]["released"]
        for key, value in (("paused", release + 1), ("resumed", latest - 1)):
            with self.subTest(key=key), patch.dict(self.tables["bodies"][0], {key: value}):
                with self.assertRaisesRegex(ValueError, "hold"):
                    verify(self.tables, self.status)

    def test_whole_wave_moves_out_of_period(self):
        # Keep all relative times in the wave. A containment check on
        # its own still accepts the shifted intervals.
        tables = deepcopy(self.tables)
        for key, width, fields in (
            ("windows", 1, ("trigger", "released", "received", "done")),
            ("bodies", 6, ("start", "paused", "resumed", "finish")),
            ("gets", 20, ("scheduled", "entered", "submitted", "header", "complete")),
        ):
            for row in tables[key][2 * width:3 * width]:
                for field in fields:
                    row[field] += 1_000_000_000
        with self.assertRaisesRegex(ValueError, "period bounds"):
            verify(tables, self.status)

    def test_changed_records(self):
        for table, key, value in (
            ("starts", "work", "chunks"), ("starts", "peak", 0),
            ("starts", "process_cpu_us", 0), ("starts", "misses", 99),
            ("windows", "trial", 1), ("gets", "lane", 1), ("bodies", "lane", 0),
            ("waves", "free_0", 0), ("waves", "same", 28), ("waves", "work", "chunks"),
            ("periods", "steady_min", 2), ("periods", "free", 0),
            ("periods", "ceiling_kib", 0), ("periods", "p99_ms", -1),
        ):
            with self.subTest(table=table, key=key), patch.dict(self.tables[table][0], {key: value}):
                with self.assertRaises(ValueError):
                    verify(self.tables, self.status)

    def test_dropped_trial_or_status(self):
        with patch.dict(self.tables, starts=self.tables["starts"][:-1]):
            with self.assertRaisesRegex(ValueError, "trial count"):
                verify(self.tables, self.status)
        with self.assertRaisesRegex(ValueError, "capture status"):
            verify(self.tables, "")
