"""Challenge the run and scalar sites without writing a modified assembly."""
from copy import deepcopy
import os
from pathlib import Path
import unittest

from . import bridge


@unittest.skipUnless(os.getenv("WIRELAB_LINE_PAIR"), "set WIRELAB_LINE_PAIR to the native build directory")
class AppendSites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["WIRELAB_LINE_PAIR"]).resolve()
        cls.dlls = [root / arm / "jit/Http11.dll" for arm in ("stock", "scratch")]
        cls.original, cls.candidate = (bridge.body.Body(dll, "read-path", "ReadMore") for dll in cls.dlls)
        bridge.check(cls.original, cls.candidate)

    def test_original_gate_still_distinguishes_builds(self):
        self.assertEqual(bridge.head_reads.line_reader(self.dlls[0]), 0)
        with self.assertRaisesRegex(ValueError, "The line reader changed"):
            bridge.head_reads.line_reader(self.dlls[1])

    def test_append_operands(self):
        for index, substitute in (
            (77, 82),    # copy count instead of run
            (83, 82),    # pass count instead of run as the append size
            (85, 83),    # start writing at run instead of count
            (130, 149),  # request room for zero bytes for a single-byte write
            (132, 149),  # store the byte at index zero
            (136, 149),  # never advance count
        ):
            method = deepcopy(self.candidate)
            method.rows[index].update({k: method.rows[substitute][k] for k in ("name", "symbol", "slot")})
            with self.subTest(index=index), self.assertRaises(ValueError):
                bridge.check(self.original, method)

    def test_jump_into_append(self):
        for branch, target in ((54, 78), (127, 133)):
            method = deepcopy(self.candidate)
            method.rows[branch]["targets"] = [method.rows[target]["start"]]
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "another path enters"):
                bridge.check(self.original, method)

    def test_outside_append(self):
        for index, mutation in (
            (89, dict(slot="System.Int32 count")),
            (102, dict(targets=[0])),
            (123, dict(targets=self.candidate.rows[123]["targets"][::-1])),
            (138, dict(name="stloc.1")),
            (151, dict(symbol="other")),
        ):
            method = deepcopy(self.candidate)
            method.rows[index].update(mutation)
            with self.subTest(index=index), self.assertRaises(ValueError):
                bridge.check(self.original, method)
