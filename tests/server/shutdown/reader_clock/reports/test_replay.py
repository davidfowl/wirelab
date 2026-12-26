"""Keep successful delivery distinct from request completion and diagnostic EOF."""
from collections import Counter
import unittest

from .replay import EMPTY_ERROR, HERE, ORDER_ERROR, check, read, response


class ReceiptReplay(unittest.TestCase):
    def setUp(self):
        self.ok, self.application, self.write = read(HERE / "trials.jsonl")[:3]

    def test_recorded_outcomes(self):
        expected = Counter({
            ("none", "pass", "200 done EOF", None): 6,
            ("input", "cancelled before handler returned", "empty EOF", ORDER_ERROR): 6,
            ("write", "write entered after grace", "empty EOF", EMPTY_ERROR): 6,
        })
        for name in ("trials", "review"):
            rows = read(HERE / f"{name}.jsonl")
            self.assertEqual(Counter((r["mode"], *check(r)) for r in rows), expected)

    def test_wrong_or_extra_bytes_cannot_pass(self):
        wire = self.ok["receipt"]["wire"]
        for broken in (wire.replace("200", "201"), wire.replace("close", "open"),
                       wire.replace("Length: 4", "Length: 5"), wire[:-1], wire + "x"):
            self.ok["receipt"]["wire"] = broken
            with self.assertRaisesRegex(ValueError, "portable success"):
                check(self.ok)

    def test_missing_eof_is_never_an_empty_eof(self):
        for end in ("timeout", "unobserved", "ConnectionResetError", "limit"):
            self.assertEqual(response(dict(end=end, wire="")), end)
            self.application["receipt"]["end"] = end
            self.assertEqual(check(self.application), ("unclassified", end, ORDER_ERROR))

    def test_no_diagnostic_repair_of_portable_failure(self):
        self.application["receipt"]["wire"] = self.ok["receipt"]["wire"]
        self.assertEqual(check(self.application), ("unclassified", "200 done EOF", ORDER_ERROR))

    def test_reject_impossible_order(self):
        self.application["receipt"]["diagnostic"] = self.application["rejected"] - 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.application)
        b = self.write["host"]["readers"][1]
        b["writeStart"] = b["holdStart"]
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.write)

    def test_changed_deadline_cannot_explain_failure(self):
        self.write["younger"] = self.write["draining"]
        with self.assertRaisesRegex(ValueError, "deadline overlap"):
            check(self.write)
