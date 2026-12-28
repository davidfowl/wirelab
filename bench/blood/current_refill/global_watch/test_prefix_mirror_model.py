"""Require the same rival view across buffered reads and seat reuse."""
import unittest

from . import model


class PrefixMirror(unittest.TestCase):
    def test_snapshots(self):
        model.check("safe", module="PrefixMirror")
        for mode, terms in (
            ("filled", ('previous = "idle"', 'guest = "prefix"', "mirror = 4", "wrote = FALSE")),
            ("cleared", ('previous = "prefix"', 'guest = "idle"', "mirror = 1", "wrote = TRUE")),
            ("gap", ('pick = "vacancy"', "mirror = 0", "epoch = 1")),
            ("second", ("generation = 2", 'previous = "oldPrefix"', "epoch = 3", "mirror = 3")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="PrefixMirror")

    def test_mutants(self):
        for mode, terms in (
            ("skipStand", ('phase = "working"', "mirror = 1", 'pick = "local"')),
            ("sticky", ('previous = "prefix"', 'guest = "idle"', "mirror = 4")),
            ("busyIdle", ('guest = "blocked"', "mirror = 1", 'pick = "local"')),
            ("skipZero", ('phase = "zero"', "mirror = 4", 'pick = "rival"')),
            ("skipEpoch", ('phase = "vacant"', "generation = 1", "epoch = 1")),
            ("reuse", ("generation = 2", 'guest = "idle"', 'pick = "vacancy"')),
            # Removing the fresh-empty precondition exposes the old zero.
            ("firstHead", ('guest = "prefix"', 'pick = "vacancy"', "mirror = 0")),
            # The original extra write preserves the stamp but loses the saving.
            ("redundant", ('guest = "prefix"', "mirror = 4", "wrote = TRUE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="PrefixMirror")
