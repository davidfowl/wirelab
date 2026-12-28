"""Two prompt watchdog visits with the first Look receiver stalled."""
import unittest

from . import model


class GuardRetry(unittest.TestCase):
    def test_handover(self):
        model.check("retry", module="GuardRetry")
        model.check("witness", "now = 4", "heldUntil = 202", "received = 2",
                    'owner = "second"', "since = 0", "offered = 3", module="GuardRetry")

    def test_mutants(self):
        for mode, stamp in (("late", 2), ("omit", 3)):
            with self.subTest(mode=mode):
                model.check(mode, "now = 4", "sent = 1", "received = 1",
                            'owner = "aside"', f"since = {stamp}", f"offered = {stamp}",
                            module="GuardRetry")
