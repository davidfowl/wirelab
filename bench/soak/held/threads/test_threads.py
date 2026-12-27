"""Controls for attribution, unclassified scans and repeated batches."""
from unittest import TestCase
from unittest.mock import patch

from .. import replay as held
from .capture import role
from .replay import HERE, grew, load, verify


class Threads(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables, cls.tasks, cls.status = load(HERE / "runs")

    def check(self):
        return verify(self.tables, self.tasks, self.status)

    def test_record(self):
        results, lines = self.check()
        self.assertEqual(len(lines), 144)
        original, _ = held.load(HERE.parent / "runs")
        self.assertEqual({r["sha256"] for r in results},
                         {r["sha256"] for r in original["starts"] if r["server"] == "C#"})
        self.assertEqual(sum(len(r["timed"]) for r in results), 2880)

    def test_label_boundaries(self):
        self.assertEqual(role(True, b"dotnet"), "main")
        self.assertEqual(role(False, b"dotnet"), "unknown")
        self.assertEqual(role(False, b".NET TP Worker"), "pool")
        self.assertEqual(role(False, b".NET TP Gate"), "runtime")
        self.assertEqual(role(False, b".NET Sockets"), "sockets")
        self.assertEqual(role(False, b".NET BGC"), "gc")
        self.assertEqual(role(False, b".NET Server GC"), "gc")
        self.assertEqual(role(False, b"worker"), "unknown")

    def test_changed_bracket(self):
        task = self.tasks[0]
        for field, value in (("role", 6), ("task", 1), ("period", 6), ("side", 2)):
            with self.subTest(field=field), patch.dict(task, {field: value}):
                with self.assertRaises(ValueError):
                    self.check()
        with self.assertRaisesRegex(ValueError, "task count"):
            verify(self.tables, self.tasks[1:], self.status)

    def test_ambiguous_scan_keeps_the_failure(self):
        row = next(r for r in self.tables["periods"]
                   if r["threads"] > self.tables["periods"][6 * r["start"]]["threads"] + 4)
        with patch.dict(row, stable_scan=0):
            results, _ = self.check()
            observation = results[row["start"]]["observations"][row["period"]]
            self.assertTrue(observation["miss"])
            self.assertEqual(observation["counts"], {"unknown": row["threads"]})
            self.assertIsNone(observation["change"])

    def test_second_batch_keeps_the_original_coordinates(self):
        for key, field, index in (("periods", "period", 3), ("windows", "turn", 9),
                                  ("bodies", "turn", 54), ("gets", "period", 180),
                                  ("waves", "period", 9)):
            with self.subTest(key=key), patch.dict(self.tables[key][index], {field: 0}):
                with self.assertRaises(ValueError):
                    self.check()

    def test_shifted_scan(self):
        row = self.tables["periods"][0]
        with patch.dict(row, scan_end=self.tables["windows"][3]["trigger"] + 1):
            with self.assertRaisesRegex(ValueError, "outside quiet"):
                self.check()

    def test_scan_cannot_skip_the_poll_waits(self):
        row = self.tables["periods"][0]
        begin = self.tables["windows"][2]["done"] + 1_000_000
        end = begin + row["scan_end"] - row["scan_begin"]
        with patch.dict(row, scan_begin=begin, scan_end=end):
            with self.assertRaisesRegex(ValueError, "poll waits"):
                self.check()

    def test_growth_limits(self):
        self.assertFalse(grew([100, 110, 100]))
        self.assertTrue(grew([100, 111, 100]))
        self.assertTrue(grew([100, 110, 110, 111, 111, 111]))
        self.assertFalse(grew([111, 111, 111]))
