import unittest
from pathlib import Path
from unittest.mock import patch

from .clocks import attribute, snapshot


class ClocksTests(unittest.TestCase):
    def test_scan_skips_exit_and_reuse(self):
        tasks = [Path(str(i)) for i in (1, 2, 3)]
        stat = b"1 (a) b) S " + b"0 " * 18
        rows = [stat + b"5", b"main\n", b"10 20 3\n", stat + b"5",
                FileNotFoundError(), stat + b"7", b"other\n", b"2 4 1", stat + b"8"]
        with patch.object(Path, "iterdir", return_value=tasks), patch.object(Path, "read_bytes", side_effect=rows):
            self.assertEqual(snapshot(1), {(1, 1, 5): (b"main", 10, 20, 3)})

    def test_role_totals_and_churn(self):
        before = {(1, 1, 1): (b"dotnet", 1, 2, 3), (1, 2, 1): (b".NET TP Worker", 5, 6, 7),
                  (1, 3, 1): (b".NET TP Worker", 2, 3, 4), (1, 4, 1): (b".NET Sockets", 1, 1, 1),
                  (1, 5, 1): (b".NET Server GC", 1, 1, 1)}
        after = {(1, 1, 1): (b"dotnet", 1, 2, 3), (1, 2, 1): (b".NET TP Worker", 7, 16, 8),
                 (1, 3, 1): (b".NET TP Worker", 7, 10, 6), (1, 4, 2): (b".NET Sockets", 0, 0, 0),
                 (1, 5, 1): (b".NET BGC", 4, 4, 4)}
        self.assertEqual(attribute(1, before, after, 6),
                         dict(groups_ns={"other": 0, "pool": 7}, wait_ns={"other": 0, "pool": 17},
                              slices={"other": 0, "pool": 3}, residual_ns=-1, matched=3,
                              renamed=1, lost=1, added=1))

    def test_reject_replaced_leader_and_regressing_counters(self):
        start = {(1, 1, 1): (b"dotnet", 1, 1, 1)}
        with self.assertRaisesRegex(ValueError, "identity"):
            attribute(1, start, {(1, 1, 2): (b"dotnet", 2, 2, 2)}, 1)
        for counters in ((0, 1, 1), (1, 0, 1), (1, 1, 0)):
            with self.assertRaisesRegex(ValueError, "backwards"):
                attribute(1, start, {(1, 1, 1): (b"dotnet", *counters)}, 1)
