"""Cost interpretation, policy mismatches and schedule errors."""
from pathlib import Path
import subprocess
from unittest import TestCase
from unittest.mock import patch

from . import replay


class Sensitivity(TestCase):
    def test_no_rounding(self):
        base = [10000000] * 3
        stage = [10000001] * 3
        self.assertEqual(replay.sensitivity(base, stage), (3, True, False))
        self.assertEqual(replay.sensitivity(stage, base), (-3, False, True))

    def test_one_large_delta_is_insufficient(self):
        self.assertEqual(replay.sensitivity([1, 1, 1], [100, 1, 1]), (99, False, False))
        self.assertEqual(replay.sensitivity([8, 8, 8], [12, 13, 5]), (6, True, False))
        with self.assertRaisesRegex(ValueError, "three CPU pairs"):
            replay.sensitivity([1, 1], [1, 1])

    def test_tie_fails_strict_comparison(self):
        proof = (Path(__file__).parent / "Cost.lean").read_text()
        changed = proof.replace("a + b + c > max", "a + b + c ≥ max")
        self.assertNotEqual(proof, changed)
        proc = subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=changed,
                              capture_output=True, text=True, timeout=90)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("counterexample", proc.stdout)


class Capture(TestCase):
    def read(self):
        root = replay.HERE / "first"
        return replay.paired.load(root / "disable"), replay.paired.records(root / "disable.jsonl")

    def block(self, order, flags):
        with (patch.object(replay.paired, "ARMS", replay.ARMS),
              patch.object(replay.paired, "PINS", replay.pins())):
            return replay.paired.block(order, flags, "disable", False)

    def test_denominator(self):
        for key in ("refused", "served", "steady_max", "steady_min"):
            order, _ = self.read()
            order[1][0][key] -= 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "fixed volume"):
                replay.costs(order[1])

    def test_missing_waves(self):
        order, _ = self.read()
        with self.assertRaisesRegex(ValueError, "fixed order"):
            replay.costs(order[1][1:])

    def test_truncated_policy(self):
        order, flags = self.read()
        with self.assertRaises(ValueError):
            self.block(order, flags[:-1])

    def test_per_process_setting(self):
        for key in ("client", "listener"):
            order, flags = self.read()
            flags[-1][key] ^= 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "wrong THP policy"):
                self.block(order, flags)

    def test_preserve_miss(self):
        order, flags = self.read()
        attempt = next(row for row in order[0] if row["work"] == "fixed" and row["build"] == "stage")
        self.assertGreater(attempt["misses"], 0)
        attempt["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.block(order, flags)

    def test_one_millisecond_redistributed(self):
        # Same process total. No second clock attests the exact period split.
        order, flags = self.read()
        before = self.block(order, flags)
        original = replay.costs(order[1])
        order[1][0]["server_cpu_ns"] += 1_000_000
        order[1][1]["server_cpu_ns"] -= 1_000_000
        self.assertEqual(self.block(order, flags), before)
        self.assertNotEqual(replay.costs(order[1]), original)
