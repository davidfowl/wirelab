"""Cross-series checks beyond the existing deployment and heap replays."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest

from .report import HERE, KINDS, ORIGINAL, compare, group, matrix, reconcile, summarize


class Split(unittest.TestCase):
    def setUp(self):
        self.old, _ = matrix(ORIGINAL)
        self.new, self.trials = matrix(HERE / "trials.jsonl")
        self.active = group(HERE / "active.jsonl", KINDS, active=True)
        self.wake = group(HERE / "wake.jsonl", KINDS)
        self.profiles = json.loads((HERE / "profiles.json").read_text())

    def test_archive(self):
        with redirect_stdout(StringIO()):
            summarize(HERE)
        self.assertEqual(sum(t["checked"] for rows in self.trials.values() for t in rows), 1_280_000)
        self.assertEqual(sum(t["checked"] for rows in self.active.values() for t in rows), 320_000)
        self.assertEqual(sum(t["burst"]["checked"] for rows in self.wake.values() for t in rows), 16_000)

    def test_historical_controls(self):
        for key in ("active", "blood", "rattle", "nginx"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(self.old, {**self.new, key: "0" * 64})
        for key in ("native/Store", "jit/Http11.dll", "self/Http11.dll", "trim/Http11.dll"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(self.old, {**self.new, key: self.old[key]})

    def check_readers(self):
        reconcile(self.new, self.active, self.wake, self.profiles)

    def test_different_app_or_client(self):
        for key in ("jit/Http11.dll", "jit/Store.dll", "active"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                reconcile({**self.new, key: "0" * 64}, self.active, self.wake, self.profiles)

    def test_different_wake_reader(self):
        self.wake["wait"][0]["library"] = self.active["both"][0]["library"]
        with self.assertRaises(ValueError):
            self.check_readers()

    def test_swapped_profiles(self):
        self.profiles["both"], self.profiles["wait"] = self.profiles["wait"], self.profiles["both"]
        with self.assertRaises(ValueError):
            self.check_readers()

    def test_missing_watcher(self):
        self.profiles["both"]["sample"]["watchers"] -= 1
        with self.assertRaises(ValueError):
            self.check_readers()
