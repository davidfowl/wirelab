"""Bound direct guest transfer under overlapping offers and cleanup."""
import unittest

from . import model


class DirectGuest(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="DirectGuest")

    def test_witnesses(self):
        for mode, terms in (
            ("full", ("closed = 0", "0 :> 7", "1 :> 38")),
            ("closed", ("closed = 1", "1 :> 38")),
            ("overlap", ("0 :> 7", "0 :> 38")),
            ("cleanup", ("joined = TRUE", "closed = 4")),
            ("eight", ("borrowed = 7", "39")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="DirectGuest")

    def test_mutants(self):
        for mode, terms in (
            ("loseClosed", ("closed = 1", "0 :> 6", "served = {}")),
            ("loseFull", ("closed = 0", "0 :> 6", "3 :> 37")),
            ("copy", ("0 :> 7", "3 :> 39")),
            ("wrong", ("0 :> 6", "served = {}", "drained = {}")),
            ("early", ("borrowed = 1", "3 :> 39")),
            ("extra", ("borrowed = 8",)),
            ("premature", ("joined = FALSE", "closed = 4")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="DirectGuest")
