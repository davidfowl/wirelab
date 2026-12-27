"""Same-length perturbations of the inspector output, independent of source builds."""
from copy import deepcopy
import os
from pathlib import Path
import unittest

from verification.body import Body
from .bridge import bounds, check, definite_writes, pc
from .slot import graph, certificate


class Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["WIRELAB_FIRST_FILL"])
        stock = root / "stock/jit/Http11.dll"
        cls.stock = Body(stock)
        cls.fill = Body(stock, "read-path", "Fill")
        cls.inline = Body(root / "inline/jit/Http11.dll")
        cls.start, cls.end = bounds(cls.stock)

    def setUp(self):
        self.changed = deepcopy(self.inline)

    def rejected(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            check(self.stock, self.changed, self.fill)

    def test_original(self):
        check(self.stock, self.changed, self.fill)

    def test_buffered_branch_skips_read(self):
        self.changed.rows[self.start + 7]["targets"] = [pc(self.changed, self.end + 1)]
        self.rejected("expected br")

    def test_reversed_selector(self):
        self.changed.rows[self.start + 117]["name"] = "beq.s"
        self.rejected("expected bne.un")

    def test_skip_leave(self):
        self.changed.rows[self.start + 169]["targets"] = [pc(self.changed, self.start + 183)]
        self.rejected("expected br")

    def test_shorter_try(self):
        self.changed.data["finalizers"][0]["TryLength"] -= 2
        self.rejected("changed finalizers")

    def test_changed_filter(self):
        self.changed.data["filters"][0]["FilterOffset"] += 1
        self.rejected("changed filters")

    def test_other_integer(self):
        raw = bytearray(self.changed.raw)
        load = self.changed.rows[self.start + 115]
        self.assertEqual(raw[load["end"] - 1], 47)
        raw[load["end"] - 1] = 50
        self.changed.raw = bytes(raw)
        self.rejected("instruction 115")

    def test_jump_into_later_load(self):
        # Bypass relocation checks to test the independent liveness pass.
        load = pc(self.changed, 445)
        self.changed.rows[self.start + 7]["targets"] = [load]
        with self.assertRaisesRegex(ValueError, "stale local"):
            definite_writes(self.changed, self.end, len(self.changed.rows), {47})
        rows, fresh = graph(self.changed, self.start, self.end)
        self.assertIn(load, fresh)
        self.assertIn(load, certificate(rows))

    def test_no_store_in_second_lifetime(self):
        self.changed.rows[444]["name"] = "ldloc.s"
        rows, fresh = graph(self.changed, self.start, self.end)
        self.assertTrue(set(fresh).intersection(certificate(rows)))

    def test_lean_rejects_missing_store(self):
        from .slot import replay

        # Bypass the structural guard. Lean must reject the changed graph
        # even with a new certificate computed from those same edges.
        self.changed.rows[444]["name"] = "ldloc.s"
        result = replay(self.changed, self.start, self.end)
        self.assertEqual(result.returncode, 1)
        self.assertIn("decide", result.stdout)
        self.assertIn("false", result.stdout)
