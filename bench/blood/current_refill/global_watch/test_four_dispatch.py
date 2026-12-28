"""Preserve observed overlap and earlier missed witnesses on the same placement."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest

from . import dispatch_width, four_dispatch

HERE = Path(__file__).parent


class FourDispatch(unittest.TestCase):
    def test_both_orders(self):
        for suffix, reverse, expected in (("", False, [(5, 2), (60, 4)]),
                                          ("-reverse", True, [(44, 2), (4, 3)])):
            with redirect_stdout(StringIO()) as out:
                path = HERE / f"four-dispatch{suffix}.jsonl"
                self.assertEqual(four_dispatch.run(path, reverse=reverse), 0)
            self.assertEqual([line for line in out.getvalue().splitlines() if line.startswith("complete visits")],
                             [f"complete visits {n} peak for one publication {p}" for n, p in expected])
            with self.assertRaisesRegex(ValueError, "wrong order"):
                four_dispatch.run(path, reverse=not reverse)

    def test_original_misses(self):
        for suffix, reverse in (("", False), ("-review", True)):
            path = HERE / f"dispatch-width{suffix}.jsonl"
            with redirect_stdout(StringIO()):
                self.assertEqual(dispatch_width.replay(path.read_text().splitlines(), reverse), 1)
