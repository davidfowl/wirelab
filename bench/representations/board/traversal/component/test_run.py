import contextlib
import io
from itertools import pairwise
from pathlib import Path
import tempfile
import unittest

from .run import report, schedule


class Scans(unittest.TestCase):
    def test_balance(self):
        orders = [order for _, case, order in schedule() if case == (14, "last", "array")]
        self.assertEqual(len(orders), 8)
        self.assertEqual(orders[4:], [o[::-1] for o in reversed(orders[:4])])
        self.assertEqual(len({pair for o in orders[:4] for pair in pairwise(o)}), 12)
        self.assertTrue(all(len(set(column)) == 4 for column in zip(*orders[:4])))

    def test_archive(self):
        data = Path(__file__).with_name("scans.csv")
        with contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as folder:
            report(data)
            lines = data.read_text().splitlines()
            bad = Path(folder) / "bad.csv"
            for rows in (lines[:-1], [lines[0], lines[2], lines[1], *lines[3:]]):
                bad.write_text("\n".join(rows))
                with self.assertRaises(ValueError):
                    report(bad)
