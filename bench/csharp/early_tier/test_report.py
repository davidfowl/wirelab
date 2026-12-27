import unittest

from .report import controls, load, validate


class Replay(unittest.TestCase):
    def setUp(self):
        self.probes, self.rows = load()

    def check(self):
        controls(self.probes, validate(self.rows))

    def test_complete(self):
        self.check()

    def test_stale_library(self):
        self.probes[1]["library"] = self.probes[0]["library"]
        with self.assertRaisesRegex(ValueError, "probe identity"):
            self.check()

    def test_callback_stall(self):
        self.probes[0]["dispatch"].update(complete=7, pending=1)
        with self.assertRaisesRegex(ValueError, "callback"):
            self.check()

    def test_later_optimization_cannot_replace_first(self):
        target = self.probes[1]["listings"]
        target.insert(0, self.probes[0]["listings"][0])
        with self.assertRaisesRegex(ValueError, "first tier"):
            self.check()

    def test_read_side_not_special(self):
        self.probes[1]["listings"] = [line.replace("Tier0)", "FullOpts)") for line in self.probes[1]["listings"]]
        with self.assertRaisesRegex(ValueError, "ReadSide"):
            self.check()

    def test_skipped_warmup_or_copy(self):
        with self.assertRaises(ValueError):
            validate(self.rows[:-1])
        self.rows[0]["windows"][1]["warm"] = 1
        with self.assertRaisesRegex(ValueError, "window"):
            self.check()

    def test_impossible_lifetime(self):
        first, last = self.rows[0]["windows"]
        last["lifetime_ns"] = first["lifetime_ns"] + last["server"]["cpu_ns"] - 1
        with self.assertRaisesRegex(ValueError, "outside"):
            self.check()

    def test_unbalanced_clocks(self):
        for name in ("server", "client"):
            clock = self.rows[0]["windows"][0][name]
            clock["residual_ns"] += 1
            with self.assertRaisesRegex(ValueError, name):
                self.check()
            clock["residual_ns"] -= 1
