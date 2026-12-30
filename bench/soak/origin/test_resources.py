"""Test the proposed budgets on a simulated origin clock without sending work."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import resources as r
from .test_limits import PID, SyntheticOrigin

START = 2 * r.SECOND
ERROR = 1_000_000


class Resources(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        self.base = self.sample()
        self.rows = [dict(self.base, began_ns=0, ended_ns=1)]
        for i, (early, late) in enumerate(r.schedule(START, ERROR)):
            for instant in (early - 1, late):
                row = deepcopy(self.base)
                row.update(began_ns=instant, ended_ns=instant + 1)
                row["cpu"]["usage_usec"] += i * r.CPU_US
                self.rows.append(row)

    def score(self, name="C#"):
        return r.score(self.rows, name, START, ERROR)

    def test_exact_limits(self):
        self.rows[-1].update(peak_bytes=r.PEAK_BYTES, hwm_kib=176 << 10)
        result = self.score()
        self.assertEqual(len(result["windows"]), 20)
        self.assertEqual((result["misses"], result["uncertain_windows"]), ([], []))

    def test_average_hides_one_overrun_and_an_uncertain_window(self):
        # Boundary 1 is one microsecond later on both counters.
        # Boundary 3 straddles the limit for both adjacent windows.
        for i, delta in ((3, 1), (4, 1), (7, -1), (8, 1)):
            self.rows[i]["cpu"]["usage_usec"] += delta
        result = self.score()
        self.assertEqual(result["misses"], ["window 1 over CPU budget"])
        self.assertEqual(result["uncertain_windows"], [3, 4])
        third = result["windows"][2]
        self.assertEqual((third["lower_usage_usec"], third["upper"]["usage_usec"]), (89_999_999, 90_000_001))

    def test_group_and_process_peaks_survive_recovery(self):
        for row in self.rows[5:]:
            row.update(peak_bytes=r.PEAK_BYTES + 1, hwm_kib=(80 << 10) + 1)
        for name in ("Blood", "Rattle"):
            self.assertEqual(self.score(name)["misses"], ["group memory peak", "process RSS high water"])
        self.assertEqual(self.score()["misses"], ["group memory peak"])

    def test_missing_or_straddling_read(self):
        for index, key, delta in ((1, "ended_ns", 1), (2, "began_ns", -1)):
            self.rows[index][key] += delta
            with self.assertRaisesRegex(ValueError, "unbracketed"):
                self.score()
            self.rows[index][key] -= delta
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.score()

    def test_reject_stale_issues_identity_or_decreasing_counters(self):
        for key, field in (("limits", "memory_bytes"), ("events", "high"), ("identity", "pid"),
                           ("identity", "group_inode"), ("identity", "start_ticks"),
                           ("cpu", "usage_usec"), ("cpu", "nr_throttled"), ("cpu", "throttled_usec")):
            row = self.rows[3][key]
            with self.subTest(field=field), patch.dict(row, {field: row[field] + 1}), self.assertRaises(ValueError):
                self.score()
        for key in ("hwm_kib", "peak_bytes"):
            with patch.dict(self.rows[3], {key: self.rows[3][key] + 1}), self.assertRaises(ValueError):
                self.score()

    def test_capture_replay_and_wrong_host(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "trial.jsonl"
        now = 0

        def sleep(seconds):
            nonlocal now
            now += round(seconds * r.SECOND)

        with patch.object(r.time, "monotonic_ns", lambda: now), patch.object(r.time, "sleep", sleep), \
                patch.object(r.limits, "inspect", side_effect=lambda pid: deepcopy(self.base)):
            r.capture(path, PID, "Blood", START, ERROR)
            self.assertEqual(r.replay(path, "Blood", START, ERROR)["misses"], [])
            with self.assertRaises(ValueError):
                r.replay(path, "Blood", START + 1, ERROR)
            with self.assertRaises(FileExistsError):
                r.capture(path, PID, "Blood", START, ERROR)
            self.base["processes"] = 2
            with self.assertRaises(r.WrongHost):
                r.capture(path.with_suffix(".bad"), PID, "Blood", START, ERROR)
            self.assertEqual(len(path.with_suffix(".bad").read_text().splitlines()), 2)
