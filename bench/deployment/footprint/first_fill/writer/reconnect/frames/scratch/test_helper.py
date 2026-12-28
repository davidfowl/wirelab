"""Negative controls on a decoded private Release build, without altering its DLL."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from verification.body import Body
from .helper import check, inspector


@unittest.skipUnless(os.getenv("WIRELAB_LINE_DLL"), "set WIRELAB_LINE_DLL to the scratch Http11.dll")
class LineStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as directory:
            cls.original = Body(Path(os.environ["WIRELAB_LINE_DLL"]).resolve(strict=True),
                                "read-path", "LineStorage", inspect=inspector(Path(directory)))
        check(cls.original)

    def test_growth_rent(self):
        # check() has established the ble.s operands and both edges to Rent.
        # Have Lean compare the decoded choice for *every* requested size.
        limit, large, small = (self.original.number(i) for i in (18, 20, 22))
        source = Path(__file__).with_name("Growth.lean").read_text()
        proof = f"""
example (n : Nat) : Growth.rent n = (if n ≤ {limit} then {small} else {large}) := by rfl
"""
        subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=source + proof,
                       text=True, check=True)

    def test_capacity_literals(self):
        for i in (18, 20, 22):
            with self.subTest(index=i), self.assertRaises(ValueError):
                h = deepcopy(self.original)
                changed = bytearray(h.raw)
                changed[h.rows[i]["start"] + 1] ^= 1
                h.raw = bytes(changed)
                check(h)

    def test_edges(self):
        for i in (8, 13, 19, 21, 29):
            with self.subTest(index=i), self.assertRaisesRegex(ValueError, "LineStorage branch"):
                h = deepcopy(self.original)
                h.rows[i]["targets"] = [h.rows[i + 1]["start"]]
                check(h)

    def test_copy_and_ownership(self):
        for i, replacement in (
            (13, dict(name="ble.s")),  # grow even at an exact fit
            (32, self.original.rows[1]),  # copy append instead of count
            (36, self.original.rows[30]),  # copy back into prior
            (38, self.original.rows[42]),  # return before copy
            (40, self.original.rows[36]),  # return the replacement
            (41, dict(name="ldc.i4.0")),  # omit clear
            (44, self.original.rows[30]),  # retain the returned lease
        ):
            with self.subTest(index=i), self.assertRaises(ValueError):
                h = deepcopy(self.original)
                h.rows[i].update(replacement)
                check(h)
