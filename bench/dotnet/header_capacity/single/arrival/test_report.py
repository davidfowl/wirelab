import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from .report import check, composition, load, report, schedule


def sample(total=1000):
    return dict(trial=1, lanes=4, requests=4096, client=[0, 2], server=[3, 4],
                cpu_ns=500000, wall_ns=1000000, allocated_bytes=400000, peak_kib=1000,
                p50_ns=500, p99_ns=total,
                phases=dict(pre=[10, 100], wire=[200, total - 300], late=[10, 100],
                            post=[10, 100], middle=[500, total]),
                tail=[[i, total, 100, total - 300, 100, 100] for i in range(41)])


class TailChecks(unittest.TestCase):
    def test_weight_in_time_and_positions(self):
        row = sample()
        row["tail"][0] = [4095, 41000, 40100, 700, 100, 100]
        check(row)
        shares, counts = composition([row])
        self.assertEqual(counts, (0, 40, 1))
        self.assertAlmostEqual(shares[0], 100 * 44100 / 81000)
        self.assertAlmostEqual(sum(shares), 100)

    def test_middle_rank_inside_and_outside_tail(self):
        row = sample()
        row["phases"]["middle"][1] = 999
        with self.assertRaises(ValueError):
            check(row)
        row["tail"][-1][0] = 64
        check(row)  # Just 39 middle GETs in the 41, so their p99 can be smaller.
        row["phases"]["middle"][1] = 1001
        with self.assertRaises(ValueError):
            check(row)

    def test_corrupt_rows(self):
        row = sample()
        tail, ranks = row["tail"], row["phases"]
        for edit in (dict(tail=None), dict(tail=tail[:-1]), dict(tail=tail + tail[:1]),
                     dict(phases={}), dict(phases=ranks | {"late": [100, 50]}),
                     dict(phases=ranks | {"wire": [100, 699]}), dict(phases=ranks | {"pre": [0, 1001]}),
                     dict(p99_ns=999), dict(p50_ns=1001), dict(wall_ns=40999), dict(cpu_ns=True)):
            with self.subTest(keys=list(edit)), self.assertRaises(ValueError):
                check(row | edit)
        for bad in ([0, 1000, 100, 700, 100, 100], [4096, 1000, 100, 700, 100, 100],
                    [1, 1001, 100, 701, 100, 100], [1, 1000, 100, 701, 100, 100],
                    [1, 1000, -1, 801, 100, 100], [1, 1000, 100.0, 700, 100, 100], [1, 1000]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check(row | {"tail": [tail[0], bad, *tail[2:]]})


class PairedReport(unittest.TestCase):
    def setUp(self):
        # Use the archived #198 manifests and supply synthetic observations in memory.
        root = Path(__file__).resolve().parents[1] / "repeat"
        self.files = {name: (root / name).read_text() for name in ("sockets.json", "builds.json")}
        patcher = patch.object(Path, "read_text", lambda path: self.files[path.name])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.rows = []
        for trial, comparison, arms in schedule():
            for arm in arms:
                total = {"before": 1000, "control": 1050, "after": 1100 if arms[0] == "before" else 1200}[arm]
                self.rows.append(sample(total) | dict(trial=trial, comparison=comparison, arm=arm))

    def replay(self, rows):
        self.files["4.jsonl"] = "\n".join(map(json.dumps, rows))
        return load(Path("."))

    def test_flags_and_order(self):
        self.replay(self.rows)
        with redirect_stdout(StringIO()) as text:
            report(Path("."))
        self.assertIn("p99 +5.00%  up 8/8  saved 0.00 B/GET  flags —", text.getvalue())
        self.assertIn("p99 +15.00%  up 8/8  saved 0.00 B/GET  flags p99", text.getvalue())
        self.assertIn("baseline first (4 pairs)  p99 +10.00%", text.getvalue())
        self.assertIn("baseline last (4 pairs)  p99 +20.00%", text.getvalue())
        self.assertIn("first/middle/last (8, 320, 0)", text.getvalue())
        self.assertIn("CPU 0.12 us/GET  wall 0.24 us/GET  p99 0.001 ms  peak 0.98 MiB  allocated 97.66 B/GET",
                      text.getvalue())

    def test_schedule_and_builds(self):
        rows = self.rows
        for bad in (rows[:-1], rows + rows[:1], [rows[1], rows[0], *rows[2:]],
                    [rows[0] | dict(server=[2, 4]), *rows[1:]]):
            with self.assertRaises(ValueError):
                self.replay(bad)
        builds = json.loads(self.files["sockets.json"])
        builds["control"]["Paired.dll"] = "0" * 64
        self.files["sockets.json"] = json.dumps(builds)
        with self.assertRaises(ValueError):
            self.replay(rows)
