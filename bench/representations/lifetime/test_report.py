"""Cross-check raw samples against the ownership and cost claims for #304."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest

from .report import check, effect, read


ROOT = Path(__file__).parent


class LifetimeTests(unittest.TestCase):
    def test_timings(self):
        for engine in ("csharp", "blood", "rattle"):
            with redirect_stdout(StringIO()):
                first = read(ROOT / (engine + ".csv"))
                repeat = read(ROOT / "repeat" / (engine + ".csv"))
                check(first, engine, 64)
                check(repeat, engine, 128)
                self.assertEqual({r["case"]: r["signature"] for r in first},
                                 {r["case"]: r["signature"] for r in repeat})

    def test_broken_pair(self):
        for key, value in (("signature", "changed"), ("build", "copy"),
                           ("n", "0"), ("rss_kib", "0"), ("cpu_ns", "nan")):
            data = read(ROOT / "csharp.csv")
            data[0][key] = value
            with self.subTest(key=key), self.assertRaises(AssertionError), redirect_stdout(StringIO()):
                check(data, "csharp", 64)

    def test_baseline_noise(self):
        data = [{name: {"cost": x} for name, x in zip(("before", "copy", "after"), values)}
                for values in [(90, 110, 95), (110, 90, 80), (100, 100, 100)]]
        base, trial, change, gap, wins = effect(data, "cost")
        self.assertEqual((base, trial, gap, wins), (100, 95, 20, 1))
        self.assertAlmostEqual(change, -5)

    def test_csharp_per_connection(self):
        rows = read(ROOT / "csharp/allocations.csv")
        self.assertEqual(len(rows), 68)
        for cycle in ("1", "2"):
            cost = {(r["build"], r["case"], int(r["requests_per_connection"])):
                    int(r["bytes"]) / int(r["count"]) for r in rows if r["repeat"] == cycle}
            for name in ("Session", "DispatchAsync", "Wire"):
                self.assertEqual(cost["after", name, 0] - cost["before", name, 0],
                                 8 if name == "Wire" else 0)
            for n in (1, 64):
                for case in ("absent", "empty", "one", "large", "two", "retained", "general"):
                    saved = (n - 1) * 40 if case in ("one", "empty", "large") else 0
                    self.assertEqual(n * (cost["after", case, n] - cost["before", case, n]), 8 - saved)

    def test_blood_retention(self):
        rows = read(ROOT / "blood/capacity.csv")
        self.assertEqual(len(rows), 258)
        for case, n in (("fresh_small", 1), ("small", 64), ("wide_first", 64)):
            data = {(r["build"], int(r["index"])): r for r in rows if r["case"] == case}
            retained = 0
            for i in range(n):
                before, after = data["before", i], data["after", i]
                self.assertEqual(before["copied_B"], after["copied_B"])
                self.assertEqual(int(before["exit_B"]), 0)
                self.assertEqual(int(after["entry_B"]), retained)
                wide = i == 0 and case == "wide_first"
                self.assertEqual(int(after["added_B"]), 8192 if wide else 64 - retained)
                retained = 0 if wide else 64
                self.assertEqual(int(after["exit_B"]), retained)

    def test_rustc_trailer_transfer(self):
        rows = read(ROOT / "rattle/memory.csv")
        self.assertEqual(len(rows), 20)
        for size in ("1", "8192"):
            data = {(r["build"], r["case"]): r for r in rows if r["reader_bytes"] == size}
            for name in ("fixed", "empty", "tiny", "echo", "wide_trailer"):
                before, after = data["before", name], data["after", name]
                self.assertEqual(before["chunk_cap"], after["trailer_start_cap"])
                self.assertEqual(before["chunk_cap"], before["post_collect_cap"])
                self.assertEqual(int(after["post_collect_cap"]), 0)
                delta = int(after["requested_bytes"]) - int(before["requested_bytes"])
                if name in ("fixed", "empty"):
                    self.assertEqual(delta, 0)
                elif size == "1" or name == "tiny":
                    self.assertEqual(delta, -8)
                else:
                    self.assertEqual(delta, 5 if name == "echo" else 0)
