"""Use the same accounting at either side of each proposed demand threshold."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import demand


def offers(refusals=0):
    lanes = []
    for index in range(20):
        refused = refusals // 20 + int(index < refusals % 20)
        lanes.append(dict(scheduled=300, attempted=300, checked=300 - refused,
                          refused=refused, failed=0, skipped=0, unattempted=0))
    return dict(period=0, rate=200, seconds=30, scheduled=6000, attempted=6000,
                checked=6000 - refusals, refused=refusals, failed=0, skipped=0, unattempted=0,
                start_lag_p99_ns=1, due_to_check_p99_ns=100_000_000, lanes=lanes)


class Demand(TestCase):
    def test_exact_limits(self):
        self.assertEqual(demand.check_period(offers(60), 200), [])
        self.assertIn("under 99% checked", demand.check_period(offers(61), 200))
        row = offers()
        row["due_to_check_p99_ns"] += 1
        self.assertTrue(demand.check_period(row, 200))

    def test_total_successes_do_not_hide_one_starved_lane(self):
        row = offers()
        for target in (row, row["lanes"][0]):
            target["refused"] = 16
            target["checked"] -= 16
        self.assertEqual(demand.check_period(row, 200), ["a lane under 95% checked"])

    def test_missing_or_invalid_latency(self):
        for value in (-1, True, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                demand.check_period(dict(offers(), due_to_check_p99_ns=value), 200)

    def test_one_missing_start(self):
        row = offers()
        for target in (row, row["lanes"][0]):
            target["skipped"] = 1
            target["attempted"] -= 1
            target["checked"] -= 1
        self.assertEqual(demand.check_period(row, 200), ["unsent or failed offers"])
        row["skipped"] = 0
        with self.assertRaises(ValueError):
            demand.check_period(row, 200)

    def test_duplicate_period_and_missing_end(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.jsonl"
            row = offers()
            for index, lane in enumerate(row["lanes"]):
                lane["turns"] = [[i, "checked", i * 5_000_000 + 1, i * 5_000_000 + 100_000_000]
                                 for i in range(index, 6000, 20)]
            records = [dict(server="C#", offers=dict(row, period=i)) for i in range(20)]

            def save():
                path.write_text("".join(json.dumps(r) + "\n" for r in records))

            save()
            self.assertTrue(demand.review(path, 200))
            records.append(dict(server="C#", periods=20, missed=0))
            save()
            self.assertEqual(demand.review(path, 200), [])
            records[1] = records[0]
            save()
            with self.assertRaises(ValueError):
                demand.review(path, 200)

    def test_short_runs_remain_misses(self):
        for name in ("csharp", "blood", "rattle"):
            path = Path(__file__).resolve().parents[1] / "arrivals" / f"{name}.jsonl"
            with self.subTest(server=name):
                issues = demand.review(path, 200)
                self.assertIn("period 0: unsent or failed offers", issues)
                self.assertIn("period 0: different traffic window", issues)
                self.assertIn("period 0: no individual timings", issues)
