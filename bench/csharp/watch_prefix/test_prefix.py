"""Captured data changes and synthetic examples for the one-step rule."""
import subprocess
import unittest

from .build import HERE, PIN, ROOT, UPDATE, alter
from .report import load, update, validate, verify


class Cost(unittest.TestCase):
    def test_clock_site(self):
        src = subprocess.check_output(["git", "show", f"{PIN}:src/csharp/SocketWatch.cs"], cwd=ROOT, text=True)
        for observer in (False, True):
            changed = alter(src, observer)
            self.assertIn("""if (!pool) handoff = Stopwatch.GetTimestamp();
                    pool = true;
                    ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);""", changed)
            self.assertEqual(changed.count("if (served != 0)"), 1)
            self.assertEqual(changed.count("if (pool || served != 0 && (share || Stopwatch.GetTimestamp() - start > BatchTicks))"), 1)
        self.assertIn(UPDATE.replace("Stopwatch.GetTimestamp()", "(handoff ?? Stopwatch.GetTimestamp())"), alter(src))
        with self.assertRaises(ValueError):
            alter(src.replace(UPDATE, ""))

    def test_signed_delta(self):
        self.assertEqual(update(51000, 20000, 1), 49063)
        self.assertEqual(update(50000, 49985, 1), 50000)
        self.assertEqual(update(50000, 50015, 1), 50000)

    def test_budget(self):
        # A second inline side excludes share=true. Only a strict budget
        # overrun can then explain handing the rest to the pool.
        with self.assertRaisesRegex(ValueError, "interval"):
            verify([[50000, 2, 200000, 200001, 53125, 53125]])
        verify([[50000, 2, 200001, 200001, 53125, 53125]])

    def test_consistent_shift_can_pass(self):
        sample = [51000, 1, 20000, 70000, 49063, 52187]
        args, expected = verify([sample])
        out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Prefix.lean", *args],
                                      text=True)
        self.assertEqual(out.splitlines(), expected)
        # Arithmetic cannot authenticate a clock. Move the first handoff
        # to the end and recompute its update. The threshold flip vanishes.
        verify([[51000, 1, 70000, 70000, 52187, 52187]])


class Archive(unittest.TestCase):
    def setUp(self):
        self.probes, self.rows = load()

    def test_replay(self):
        validate(self.probes, self.rows)

    def test_changed_update(self):
        self.probes[-1]["samples"][0][4] += 1
        with self.assertRaisesRegex(ValueError, "update"):
            validate(self.probes, self.rows)

    def test_wrong_probe(self):
        self.probes[0]["library"] = self.rows[0]["ids"]["prefix"]
        with self.assertRaisesRegex(ValueError, "library"):
            validate(self.probes, self.rows)

    def test_blocked_peer(self):
        self.probes[1]["dispatch"]["complete"] = 7
        with self.assertRaisesRegex(ValueError, "callback"):
            validate(self.probes, self.rows)

    def test_changed_cpu(self):
        self.rows[1]["windows"][0]["server"]["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "server"):
            validate(self.probes, self.rows)
