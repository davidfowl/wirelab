"""Exercise two workers reusing independent head snapshots across a park."""
import unittest

from . import model


class HeadSpare(unittest.TestCase):
    def test_orders(self):
        model.check("safe", module="HeadSpare")
        for mode, terms in (
            ("upload", ('phase = "after reuse"', 'other = "normal"', "capacity = 512", "<<1, 2>>")),
            ("output", ('phase = "after reuse"', 'other = "error"', "capacity = 513", "<<1, 2, 4, 5>>")),
            ("overlap", ('other = "running"', 'phase = "resuming"', "calls = 1")),
            ("edge", ('phase = "done"', "caps = <<512, 0>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="HeadSpare")

    def test_controls(self):
        for mode, terms in (
            ("whole", ('phase = "parked"', "<<1, 2, 3")),
            ("old", ('phase = "parked"', "<<1, 2, 3")),
            ("alias", ("parked = 1", "spare = 1")),
            ("strict", ("capacity = 512", "parked = 1")),
            ("borrow", ('other = "running"', 'phase = "resuming"', "<<9>>")),
            ("replay", ('kind = "output"', "calls = 2")),
            ("dirty", ('other = "normal"', "<<9>>")),
            ("error", ('other = "error"', "<<9>>")),
            ("large", ("caps = <<513, 0>>",)),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="HeadSpare")
