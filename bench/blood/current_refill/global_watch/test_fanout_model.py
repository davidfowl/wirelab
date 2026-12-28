"""Check direct fanout against competing donors, closure and receives."""
import unittest

from . import model


class Fanout(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="Fanout")
        model.check("packed", "closed = 0", "<<3, 0, 1, 2>>", module="Fanout")
        for mode, closed in (("full", 0), ("closed", 1)):
            with self.subTest(mode=mode):
                model.check(mode, f"closed = {closed}", "<<3, 0, 1>>", "<<3, 1>>", module="Fanout")

    def test_mutants(self):
        for mode, terms in (
            ("repeat", ("3 :> <<3, 3>>",)),
            ("overfill", ("0 :> <<0, 3>>", "<<3, 0>>")),
            ("break", ("served = {3}", "3 :> <<3, 0>>", "closed = 1", "batch = 24")),
            ("breakFull", ("served = {3}", "3 :> <<3, 0>>", "closed = 0", "batch = 24")),
            ("move", ("served = {}", "received = {}")),
            ("wrong", ("<<1>>", "received = {}")),
            ("steal", ("received = {<<0, 3>>}",)),
            ("copy", ("received = {<<0, 0>>}", "0 :> <<0>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="Fanout")
