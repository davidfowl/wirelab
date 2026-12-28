"""Controls on the decoded ReadMore pair. Never alter either measured file."""
from copy import deepcopy
import os
from pathlib import Path
import unittest

from verification import body, head_reads
from . import reader


@unittest.skipUnless(os.getenv("WIRELAB_LINE_PAIR"), "set WIRELAB_LINE_PAIR to the window build directory")
class WindowReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["WIRELAB_LINE_PAIR"]).resolve()
        cls.dlls = [root / arm / "jit/Http11.dll" for arm in ("stock", "scratch")]
        cls.stock, cls.candidate = (body.Body(dll, "read-path", "ReadMore") for dll in cls.dlls)
        reader.check(cls.stock, cls.candidate)

    def test_original_listing_remains_strict(self):
        self.assertEqual(head_reads.line_reader(self.dlls[0]), 0)
        with self.assertRaisesRegex(ValueError, "The line reader changed"):
            head_reads.line_reader(self.dlls[1])

    def test_all_ordinal_edges(self):
        for i, row in enumerate(self.candidate.rows):
            if not row["targets"]:
                continue
            with self.subTest(i=i), self.assertRaises(ValueError):
                changed = deepcopy(self.candidate)
                changed.rows[i]["targets"][0] = 0
                reader.check(self.stock, changed)

    def test_insertions(self):
        for i, op in (
            (18, "brtrue.s"), (22, "cgt"), (44, "blt.s"), (47, "bgt.s"),
            (50, "nop"), (52, "ldloc.2"), (60, "ldloc.2"), (70, "sub"),
            (73, "brfalse.s"), (83, "brfalse.s"), (92, "ldloc.2"),
            (149, "brfalse.s"), (164, "bne.un.s"), (224, "brfalse.s"),
            (176, "brfalse.s"), (236, "brfalse.s"), (258, "brfalse.s"),
        ):
            with self.subTest(i=i), self.assertRaises(ValueError):
                changed = deepcopy(self.candidate)
                changed.rows[i]["name"] = op
                reader.check(self.stock, changed)

    def test_capacity_and_slots(self):
        for i in (46, 66, 86, 147, 230):
            with self.subTest(i=i), self.assertRaises(ValueError):
                changed = deepcopy(self.candidate)
                raw = bytearray(changed.raw)
                raw[changed.rows[i]["start"] + 1] ^= 1
                changed.raw = bytes(raw)
                reader.check(self.stock, changed)

    def test_wrong_owner(self):
        for i in (40, 82, 90, 97, 159, 179, 239, 261):
            with self.subTest(i=i), self.assertRaises(ValueError):
                changed = deepcopy(self.candidate)
                changed.rows[i]["symbol"] = "Wire::Byte[] other"
                reader.check(self.stock, changed)
