"""Check each publication separately from what later dispatch observes."""
import unittest

from . import model


class ConfirmCost(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="ConfirmCost")
        for mode, terms in (
            ("lost", ("before = <<30000, 30000, 0>>", "written = <<50000, 50000, 0>>",
                      "sampled = 2", "observed = 50000", "quick = TRUE")),
            ("fresh", ("before = <<30000, 50000, 0>>", "written = <<50000, 93750, 0>>",
                       "observed = 93750", "quick = FALSE")),
            ("cool", ("written = <<50000, 26250, 0>>", "observed = 26250")),
            ("round", ("spent = <<400000, 400000, 50007>>", "observed = 50000", "quick = TRUE")),
            ("confirm", ("spent = <<400000, 400000, 50008>>", "observed = 50001", "quick = FALSE")),
            ("unclipped", ("cost = 76250", "sampled = 0")),
            ("inclusive", ("cost = 50000", "written = <<50000, 50000, 0>>")),
            ("strict", ("observed = 50000", "quick = FALSE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ConfirmCost")
