"""Does a first-idle wake carry the peer safely across a donor release?"""
import unittest

from . import model


class ArmedMove(unittest.TestCase):
    def test_orders(self):
        model.check("safe", module="ArmedMove")
        for mode, terms in (
            ("delay", ("remote = TRUE", "epoch = 2", 'wake = "owed"')),
            ("timer", ('result = "wait"', 'wake = "timer"')),
            ("retry", ("retried = TRUE", "seen = 1300", 'result = "wait"')),
            ("localWake", ("remote = FALSE", 'wake = "bell"', 'result = "wait"')),
            ("lose", ("remote = TRUE", 'wake = "none"', 'phase = "poll"')),
            ("local", ("remote = TRUE", "released = 0", 'result = "notice"')),
            ("cached", ("seen = 0", "released = 1300", 'result = "notice"')),
            ("skipEpoch", ("snapshot = 0", "epoch = 1", 'result = "notice"')),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ArmedMove")
