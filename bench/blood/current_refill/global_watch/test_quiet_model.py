"""Check the first local idle wake under competing puts and repeated polls."""
from itertools import product
from pathlib import Path
import subprocess
import unittest

from . import model


class QuietTable(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="QuietTable")
        # A zero-count snapshot can be followed by two parked guests and
        # just one sticky bell. Require TLC to actually reach this case.
        model.check("witness", 'phase = "poll"', "count = 2", "timer = FALSE",
                    "bell = TRUE", module="QuietTable")
        for mistake in ("ignore", "pulse", "late"):
            with self.subTest(mistake=mistake):
                model.check(mistake, 'phase = "poll"', "timer = FALSE",
                            "bell = FALSE", 'workers = <<"free", "free">>', module="QuietTable")
        for mistake, seat in (("partial", "partial"), ("withdraw", "busy")):
            with self.subTest(mistake=mistake):
                model.check(mistake, "count = 1", f'"{seat}"', module="QuietTable")

    def test_predicates(self):
        rows = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("QuietTable.lean")],
            text=True).splitlines()
        flags = (False, True)
        cases = product(flags, flags, range(3), range(3))
        for row, (grouped, full, before, after) in zip(rows, cases, strict=True):
            probe = not grouped or before != 0
            wake = grouped and full and before == 0 and after != 0
            self.assertEqual(row, f"{grouped} {full} {before} {after} {probe} {wake}".lower())
