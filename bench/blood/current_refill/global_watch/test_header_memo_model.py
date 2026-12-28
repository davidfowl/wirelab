"""Compare a one-entry client memo against each thread's own header history."""
import unittest

from . import model


class HeaderMemo(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="HeaderMemo")
        model.check("both", "checked = <<4, 4>>", "<<FALSE, TRUE, FALSE, FALSE>>",
                    "<<FALSE, FALSE, TRUE, FALSE>>", module="HeaderMemo")
        model.check("overlap", "checking = {1, 2}", "owner |-> 1", "owner |-> 2",
                    module="HeaderMemo")
        model.check("bad", "failed = {1}", "<<FALSE, TRUE>>", module="HeaderMemo")

    def test_controls(self):
        for mode, terms in (
            ("stale", ('key |-> "B"', "close |-> FALSE", "<<FALSE, TRUE, FALSE>>")),
            ("first", ("<<FALSE, TRUE, TRUE>>", 'key |-> "A"')),
            ("semantic", ("<<FALSE, TRUE>>", 'key |-> "A"')),
            ("global", ("<<TRUE>>",)),
            ("mutate", ('key |-> "A"', "close |-> TRUE")),
            ("skip", ("<<FALSE, TRUE>>", "checked = <<1, 0>>", "checking = {}")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="HeaderMemo")
