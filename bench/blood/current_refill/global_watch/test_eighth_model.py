"""Separate the full-prefix impossibility from an eligible silent owner."""
import unittest

from . import model


class Eighth(unittest.TestCase):
    def test_capacity(self):
        model.check("safe", module="Eighth")
        for mode, terms in (
            ("prompt", ('eighth = "silent"', "verified = 999", "passed = TRUE")),
            ("boundary", ('eighth = "silent"', "verified = 1000", "passed = FALSE")),
            ("blocked", ('eighth = "prefix"', "now = 1000", "admitted = FALSE")),
            ("later", ('eighth = "answered"', "verified = 1050", "passed = FALSE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="Eighth")

    def test_controls(self):
        for mode, terms in (
            ("early", ('eighth = "prefix"', "now = 0", "admitted = FALSE")),
            ("wrong", ('eighth = "silent"', "now = 0", "admitted = FALSE")),
            ("extra", ('eighth = "prefix"', "now = 0", "admitted = TRUE")),
            ("inclusive", ("verified = 1000", "passed = TRUE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="Eighth")
