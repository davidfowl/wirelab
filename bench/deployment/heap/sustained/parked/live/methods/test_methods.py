import unittest

from .report import HERE, discrepancies, load, read, validate


class Waiting(unittest.TestCase):
    def setUp(self):
        self.rows = load()
        self.reference = read()

    def test_both_orders(self):
        validate(self.rows, self.reference)

    def test_same_sizes_wrong_caller(self):
        fill = next(m for m in self.rows[1]["methods"] if m["Name"] == "Fill")
        fill["Next"] = "RequestLine"
        with self.assertRaisesRegex(ValueError, "wait chain"):
            validate(self.rows, self.reference)

    def test_same_histogram_swapped_methods(self):
        for m in self.rows[1]["methods"]:
            m["Name"] = {"Session": "Fill", "Fill": "Session"}.get(m["Name"], m["Name"])
        with self.assertRaisesRegex(ValueError, "wait chain"):
            validate(self.rows, self.reference)

    def test_stale_library(self):
        self.rows[1]["library"] = self.rows[0]["library"]
        with self.assertRaisesRegex(ValueError, "identity"):
            validate(self.rows, self.reference)

    def test_closed_snapshot_keeps_session(self):
        self.rows[2]["methods"].append(next(m for m in self.rows[0]["methods"] if m["Name"] == "Session"))
        with self.assertRaisesRegex(ValueError, "wait chain"):
            validate(self.rows, self.reference)

    def test_gc_disagrees_but_totals_still_match(self):
        counts = self.rows[1]["continuations"]
        # Replace two 448-byte objects with one of each adjacent size.
        counts["448"] -= 2
        counts.update({"440": 1, "456": 1})
        with self.assertRaisesRegex(ValueError, "GC graph disagreement"):
            validate(self.rows, self.reference)

    def test_keep_ownership_misses_visible(self):
        misses = list(discrepancies(self.rows))
        self.assertEqual(sum("unclassified arrays" in problem for _, problem in misses), 8)
        self.assertEqual([row for row, problem in misses if "socket" in problem], [self.rows[1]])
        for row in self.rows:
            for key in ("inputs", "outputs", "splitLines", "receiveInputs"):
                self.assertEqual(row["owners"][key], 0)

    def test_repeat_after_compiler_released_memory(self):
        repeat = load(HERE / "repeat")
        validate(repeat, self.reference)
        self.assertEqual(list(discrepancies(repeat)), [])
        for earlier, later in zip(self.rows, repeat):
            self.assertEqual(earlier["methods"], later["methods"])
