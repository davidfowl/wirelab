"""Check recorded order, build identity, controls and original budgets."""
from pathlib import Path
from unittest import TestCase

from bench.soak.rattle.worker_recovery import report


class Replay(TestCase):
    def setUp(self):
        folder = Path(__file__).parent
        self.attempts = list(report.read(folder, "attempts.csv"))
        self.samples = list(report.read(folder, "samples.csv"))

    def replay(self):
        return list(report.summarize(self.attempts, self.samples))

    def test_trial_order_and_completeness(self):
        self.assertEqual(len(self.replay()), 16)
        self.attempts[0], self.attempts[1] = self.attempts[1], self.attempts[0]
        with self.assertRaisesRegex(ValueError, "wrong order"):
            self.replay()
        self.attempts[0], self.attempts[1] = self.attempts[1], self.attempts[0]
        self.samples.pop()
        with self.assertRaisesRegex(ValueError, "missing period"):
            self.replay()

    def test_wrong_work(self):
        for name in ("reuse", "reconnect", "fixed"):
            row = next(r for r in self.samples if r["work"] == name)
            for key in ("served", "refused", "steady_min", "steady_max"):
                row[key] += 1
                with self.subTest(work=name, field=key), self.assertRaisesRegex(ValueError, "counts"):
                    self.replay()
                row[key] -= 1

    def test_identity(self):
        self.attempts[1]["sha256"] = self.attempts[0]["sha256"]
        with self.assertRaisesRegex(ValueError, "same build"):
            self.replay()

    def test_short_clock(self):
        self.attempts[0]["process_cpu_us"] = 1
        with self.assertRaisesRegex(ValueError, "incomplete CPU"):
            self.replay()

    def test_unreported_peak(self):
        self.samples[0]["quiet_kib"] = self.samples[0]["ceiling_kib"] + 1
        self.attempts[0]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing memory"):
            self.replay()

    def test_invented_success(self):
        # Single-period controls have no growth check. A lost reply,
        # slowest GET or post-traffic leak must still prevent a pass.
        for key, value in (("errors", 1), ("free", 0), ("slowest_ms", 2001)):
            sample = self.samples[-1]
            saved = sample[key]
            sample[key] = value
            self.attempts[-1]["misses"] = 0
            with self.subTest(field=key), self.assertRaises(ValueError):
                self.replay()
            sample[key] = saved

    def test_unreported_growth(self):
        self.samples[0]["quiet_kib"] = 1000
        self.samples[1]["quiet_kib"] = 1101
        self.attempts[0]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing memory"):
            self.replay()

    def test_recorded_outcomes(self):
        rows = self.replay()
        self.assertEqual([r["misses"] for r in rows], [1, 2, 1, 2] + [1] * 4 + [0] * 8)
        for row in self.samples:
            self.assertEqual(row["errors"], 0)
            self.assertEqual((row["free"], row["sockets"], row["threads"]), (33554432, 2, 67))
        self.assertEqual([(r["work"], r["start"], r["period"]) for r in self.samples
                          if r["slowest_ms"] > 2000], [("mixed", 1, 1)])
