"""Keep long-run verdicts and short-workload progress tied to both timed binaries."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from ..long_run.measure import measure
from ..report import read
from ..turnover.replay import verify_period
from . import replay
from .replay import load, verify


class Saved(TestCase):
    def setUp(self):
        self.data = load(Path(__file__).parent)

    def test_all_starts(self):
        records = verify(*self.data)
        self.assertEqual([len(table) for table in self.data], [16, 192, 576, 12, 32])
        self.assertEqual(len(records), 28)
        self.assertEqual([r["served"] for r in records[:16]], [1296] * 16)
        for work, count in (("tiny", 144), ("reconnect", 960)):
            self.assertEqual([r["served"] for r in records if r["work"] == work], [count] * 4)
        for key in ("server_cpu_ns", "driver_ns", "queued_ns", "served", "refused"):
            self.assertEqual(sum(r[key] for r in records), sum(r[key] for r in self.data[1] + self.data[4]))
        for row in records:
            self.assertEqual(row["peak_miss"], row["over"])
            failed = any(row.get(k) for k in ("misses", "over", "cold_miss", "quiet_over"))
            self.assertEqual(row["release_miss"], int(failed))

    def test_lean_receives_only_twelve_period_runs(self):
        with patch.object(replay, "check_lean") as check:
            records = verify(*self.data, lean=True)
        check.assert_called_once_with(self.data[1], records[:16])

    def test_pairs(self):
        records = verify(*self.data)
        pairs = list(replay.pairs(records))
        self.assertEqual(len(pairs), 14)
        self.assertEqual([a["build"] for a, _ in pairs], ["baseline"] * 14)
        self.assertEqual([b["build"] for _, b in pairs], ["targeted"] * 14)
        records[1]["served"] -= 1
        with self.assertRaisesRegex(ValueError, "unequal work"):
            list(replay.pairs(records))

    def test_only_quiet_rollup_exceeds_limit(self):
        attempts, rows, *_ = self.data
        below = next(a for a in attempts if not (a["over_peak"] or a["quiet_over"]))
        row = next(r for r in rows if r["start"] == below["start"])
        row["quiet_rollup_kib"] = row["ceiling_kib"] + 1
        below["quiet_over"] = 1
        result = verify(*self.data)[below["start"]]
        self.assertEqual(result["observed_peak_kib"], row["ceiling_kib"] + 1)
        self.assertEqual((result["peak_miss"], result["quiet_over"], result["release_miss"]), (0, 1, 1))

    def test_different_builds(self):
        # Each series alone still sees two distinct, stable binaries.
        for attempt in self.data[3]:
            if attempt["build"] == "targeted":
                attempt["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "binary changed between comparisons"):
            verify(*self.data)

    def test_progress_and_observations(self):
        attempts, _, waves, _, extra = self.data
        reconnect = next(r for r in extra if r["work"] == "reconnect")
        for row, key, value in ((attempts[-1], "start", 0), (waves[-1], "same", 28),
                                (extra[0], "driver_ns", 0), (reconnect, "served", 319),
                                (reconnect, "reset", 1),
                                (extra[-1], "steady_min", 0)):
            saved = row[key]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(*self.data)
            row[key] = saved

    def test_missing_verdict(self):
        for table, key in ((0, "cold_miss"), (0, "quiet_over"), (3, "over_peak")):
            self.data[table][-1][key] ^= 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(*self.data)
            self.data[table][-1][key] ^= 1


class Interrupted(TestCase):
    def test_incomplete_schedule(self):
        with self.assertRaisesRegex(ValueError, "unexpected builds"):
            measure({}, iter(()), None)

    def test_interrupted_start_is_not_a_completed_comparison(self):
        folder = Path(__file__).parent / "interrupted"
        rows, waves = (list(read(folder, name)) for name in ("samples.csv", "waves.csv"))
        self.assertEqual((len(rows), len(waves)), (2, 7))
        for i, row in enumerate(rows):
            verify_period(row, waves[i * 3:(i + 1) * 3], 0, 0)
        self.assertEqual((waves[-1]["period"], waves[-1]["wave"]), (2, 0))
        with self.assertRaisesRegex(ValueError, "start count"):
            verify([], rows, waves, [], [])
