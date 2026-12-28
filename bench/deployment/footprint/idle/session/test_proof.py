"""Change decoded operations separately from the real compiled control."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .proof import Body, check, inspector


@unittest.skipUnless("WIRELAB_SESSION_PAIR" in os.environ, "requires the live pair")
class Counter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dll = Path(os.environ["WIRELAB_SESSION_PAIR"]).resolve() / "scratch/jit/Http11.dll"
        with TemporaryDirectory() as tmp:
            tool = inspector(Path(tmp))
            cls.loop = Body(dll, inspect=tool)
            cls.step = Body(dll, "ExchangeStep", inspect=tool)
        check(cls.loop, cls.step)

    def test_zero_continues(self):
        loop = deepcopy(self.loop)
        loop.rows[42]["name"] = "brfalse.s"
        with self.assertRaises(ValueError):
            check(loop, self.step)

    def test_ignored_result(self):
        loop = deepcopy(self.loop)
        loop.rows[40]["name"] = "pop"
        with self.assertRaisesRegex(ValueError, "counter writes"):
            check(loop, self.step)

    def test_terminal_result(self):
        step = deepcopy(self.step)
        step.rows[918]["name"] = "ldc.i4.1"
        with self.assertRaises(ValueError):
            check(self.loop, step)

    def test_missing_debit_path(self):
        step = deepcopy(self.step)
        # A new edge into the first instruction of an otherwise valid
        # return block bypasses the update. Local block checks alone pass.
        source = next(r for r in step.rows[:50] if r["flow"] == "Cond_Branch")
        source["targets"] = [step.rows[927]["start"]]
        with self.assertRaisesRegex(ValueError, "resume without debit"):
            check(self.loop, step)

    def test_repeated_debit_path(self):
        step = deepcopy(self.step)
        source = next(r for r in step.rows[154:300] if r["flow"] == "Cond_Branch")
        source["targets"] = [step.rows[151]["start"]]
        with self.assertRaisesRegex(ValueError, "repeated debit"):
            check(self.loop, step)

    def test_bypass_result_store(self):
        step = deepcopy(self.step)
        source = next(r for r in step.rows[:50] if r["flow"] == "Cond_Branch")
        source["targets"] = [step.rows[998]["start"]]
        with self.assertRaisesRegex(ValueError, "unchecked result path"):
            check(self.loop, step)
