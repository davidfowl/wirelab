"""Challenge the one-shot idle notification independently of other wakes."""
import unittest

from . import model


class ArmedIdle(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="ArmedIdle")
        for mode, terms in (
            ("refill", ('"preserved"', "awaiting = TRUE", '"idle"', '"partial"')),
            ("kept", ('seats = <<"partial", "idle">>', "issued = 1", "bell = TRUE")),
            ("both", ('phase = "armed"', 'seats = <<"idle", "idle">>', "issued = 1")),
            ("rearm", ('workers = <<"ring", "check">>', "timer = FALSE", "issued = 1")),
            ("timer", ('workers = <<"ring", "free">>', "timer = TRUE", "issued = 0")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ArmedIdle")

    def test_lost_wake(self):
        for mode, detail in (("omit", "issued = 0"), ("prefix", '"partial"'),
                             ("drop", "issued = 1"), ("pulse", "issued = 1"), ("late", "issued = 1")):
            with self.subTest(mode=mode):
                model.check(mode, 'phase = "poll"', "timer = FALSE", "bell = FALSE",
                            'workers = <<"free", "free">>', detail, module="ArmedIdle")

    def test_extra_obligations(self):
        model.check("stale", '"spurious"', '"idle"', "awaiting = FALSE", module="ArmedIdle")
        model.check("stalePrefix", '"spurious"', '"partial"', '"idle"', module="ArmedIdle")
        model.check("old", "timer = TRUE", "issued = 1", module="ArmedIdle")
        model.check("redundant", "timer = TRUE", "issued = 1", module="ArmedIdle")
        model.check("twice", "timer = FALSE", "issued = 2", module="ArmedIdle")
