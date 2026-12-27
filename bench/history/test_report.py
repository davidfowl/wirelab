import csv
import json
import unittest

from .capture import HERE
from .report import check_pair, render, round_leads
from . import test_capture


class History(unittest.TestCase):
    def setUp(self):
        # The fixture invokes the real capture with a synthetic driver.
        self.capture = test_capture.Capture()
        self.capture.setUp()
        self.addCleanup(self.capture.doCleanups)
        self.root = self.capture.folder.parents[1] / "history"
        self.root.mkdir()
        self.capture.folder = self.root / "runs/same-id"
        self.runfile = self.capture.folder / "manifest.json"
        initial = json.loads((HERE / "legacy.json").read_text())[0]
        initial["path"] = "library.csv"
        (self.root.parent / "library.csv").symlink_to(HERE.parent / "library.csv")
        (self.root / "legacy.json").write_text(json.dumps([initial]))

    def test_complete_attempt(self):
        self.capture.run_capture(test_capture.COMPLETE)
        views = render(self.root)
        self.assertEqual(views["summary.csv"].count("same-id,"), 3)
        self.assertIn("50,000", views["RESULTS.md"])
        self.assertIn("| Clients | Warmup | Measured | Trials |", views["RESULTS.md"])
        self.assertIn("](runs/same-id/trials.csv) | 1 | 64 | 64 | 1 |", views["RESULTS.md"])
        rows = csv.DictReader(views["summary.csv"].splitlines())
        tied = [(r["throughput_leads"], r["p99_leads"]) for r in rows if r["run"] == "same-id"]
        self.assertEqual(tied, [("1", "1")] * 3)
        self.assertEqual(views["RESULTS.md"].count("| 1/1 | 1/1 |"), 3)
        record = self.capture.manifest()
        for field, change in (("exit", 1), ("source", ""), ("host", {}), ("command", ["python"]),
                              ("sha256", "0" * 64), ("requests", 128),
                              ("binaries", {**record["binaries"], "verdict": "1" * 64})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.runfile.write_text(json.dumps(record | {field: change}))
                render(self.root)

    def test_separate_leads_in_matching_rounds(self):
        # At 64 requests, the two elapsed times both round to 50,000 requests/s.
        slow = dict(wall_ns=1280001, p99_us=20)
        fast = dict(wall_ns=1280000, p99_us=30)
        data = {"A": [fast, slow, fast], "B": [slow, fast, slow]}
        self.assertEqual(round_leads(data, "wall_ns"), {"A": 2, "B": 1})
        self.assertEqual(round_leads(data, "p99_us"), {"A": 1, "B": 2})
        with self.assertRaises(ValueError):
            round_leads(data | {"C": [fast]}, "wall_ns")

    def test_changed_capture(self):
        self.capture.run_capture(test_capture.COMPLETE)
        path = self.capture.folder / "trials.csv"
        path.write_bytes(path.read_bytes().replace(b"30.0", b"31.0"))
        with self.assertRaisesRegex(ValueError, "changed trial file"):
            render(self.root)

    def test_unfinished_or_failed_attempt(self):
        with self.assertRaises(ValueError):
            self.capture.run_capture(test_capture.PARTIAL)
        for status in ("failed", "running"):
            self.runfile.write_text(json.dumps(self.capture.manifest() | {"status": status}))
            views = render(self.root)
            self.assertNotIn("same-id", views["summary.csv"])
            self.assertIn("same-id", views["RESULTS.md"])
            self.assertIn(status, views["RESULTS.md"])

    def test_quota_delta_and_counter_reset(self):
        self.capture.run_capture(test_capture.COMPLETE)
        record = self.capture.manifest()
        host = record["host"]
        host["cpu_before"] = dict(nr_periods=10, nr_throttled=1, throttled_usec=10)
        host["cpu_after"] = dict(nr_periods=50, nr_throttled=3, throttled_usec=64)
        self.runfile.write_text(json.dumps(record))
        self.assertIn("2 throttled periods across 40 quota periods and 54 µs", render(self.root)["RESULTS.md"])
        host["cpu_after"]["nr_periods"] = 1
        self.runfile.write_text(json.dumps(record))
        self.assertIn("counters reset", render(self.root)["RESULTS.md"])
        host["cpu_after"]["nr_periods"] = True
        self.runfile.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "invalid cgroup"):
            render(self.root)

    def test_matched_loads(self):
        self.capture.run_capture(test_capture.COMPLETE)
        one = self.capture.manifest() | dict(requests=256, warmup=256)
        four = one | dict(lanes=4, host=one["host"] | {"cpu_after": None})
        check_pair(one, four)
        for key, value in (("source", "b" * 40), ("status", "failed"), ("lanes", 1),
                           ("warmup", 512), ("requests", 512), ("trials", 2),
                           ("servers", one["servers"][::-1]),
                           ("binaries", one["binaries"] | {"Blood": "b" * 64}),
                           ("host", one["host"] | {"quota": "10000 100000"})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_pair(one, four | {key: value})

    def test_run_ids_do_not_reorder_history(self):
        self.capture.run_capture(test_capture.COMPLETE)
        second = self.root / "runs/alphabetically-first"
        second.mkdir()
        original = self.capture.manifest()
        later = original | dict(started="2100-01-01T00:00:00+00:00", finished="2100-01-01T00:00:01+00:00")
        (second / "manifest.json").write_text(json.dumps(later))
        (second / "trials.csv").write_bytes(test_capture.COMPLETE)
        text = render(self.root)["RESULTS.md"]
        self.assertLess(text.index("## same-id"), text.index("## alphabetically-first"))
