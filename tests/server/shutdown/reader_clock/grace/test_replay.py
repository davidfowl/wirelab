"""Regression checks for the matched series and third-reader controls."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .. import capture
from .replay import ARMS, HERE, MS, locate, observe, order, read


class GraceTests(unittest.TestCase):
    def test_positions_and_predecessors(self):
        for busy in (False, True):
            matrix = [[arm for i, b, arm in order() if i == block and b == busy] for block in range(4)]
            for row in (*matrix, *zip(*matrix)):
                self.assertCountEqual(row, ARMS)
            self.assertCountEqual([(a, b) for row in matrix for a, b in zip(row, row[1:])],
                                  [(a, b) for a in ARMS for b in ARMS if a != b])

    def test_retain_all_rows(self):
        rows = read(HERE / "compare.jsonl")
        self.assertEqual(sum("error" not in r["verdict"] for r in rows), 27)
        self.assertEqual(Counter(r["arm"] for r in rows if observe(r) is None),
                         Counter(plain=2, wrapper=1, trace=1))
        missed = [r for r in rows if "error" in r["verdict"] and observe(r) is not None]
        self.assertEqual([r["arm"] for r in missed], ["dump"])
        host = missed[0]["host"]
        limit = missed[0]["draining"] + 2100 * MS
        self.assertLessEqual(host["callback"], limit)
        self.assertGreater(host["readers"][2]["observed"], limit)

    def test_same_binaries_and_placement(self):
        for key, change in (("server", 0), ("binaries", ["a" * 64, "b" * 64])):
            lines = (HERE / "compare.jsonl").read_text().splitlines()
            lines[2] = json.dumps(dict(json.loads(lines[2]), **{key: change}))
            with TemporaryDirectory() as directory:
                path = Path(directory) / "changed.jsonl"
                path.write_text("\n".join(lines))
                with self.assertRaisesRegex(ValueError, "binary changed|placement"):
                    read(path)

    def test_crossing_does_not_depend_on_label(self):
        for row in read(HERE / "detail.jsonl", True):
            control = row["arm"] == "hold"
            d = row["host"]["detail"]
            if control:
                self.assertGreaterEqual(d["resuming"] - d["notified"], 399 * MS)
            row["arm"] = "detail" if control else "hold"
            d["delay_ms"] = 0 if control else 400
            self.assertEqual(locate(row), "resume" if control else "pass")

    def test_ambiguous_notification(self):
        for event in ("registered", "cancelled", "notified"):
            row = read(HERE / "detail.jsonl", True)[1]
            row["host"]["detail"][event] = 0
            self.assertEqual(locate(row), "inconclusive")
        row = read(HERE / "detail.jsonl", True)[1]
        d = row["host"]["detail"]
        d["cancelled"] = d["notified"] + 1
        self.assertEqual(locate(row), "inconclusive")

    def test_cutoff_really_crossed(self):
        row = read(HERE / "detail.jsonl", True)[1]
        d = row["host"]["detail"]
        d["resuming"] = row["draining"] + 2100 * MS
        self.assertEqual(locate(row), "GetResult")
        d["resuming"] += 1
        self.assertEqual(locate(row), "resume")

    def test_early_rejection_needs_evidence(self):
        row = read(HERE / "compare.jsonl")[0]
        row["younger"] += 1000 * MS
        with self.assertRaisesRegex(ValueError, "setup rejection"):
            observe(row)

    def test_partial_snapshot_keeps_portable_error(self):
        with TemporaryDirectory() as directory, patch.object(
                capture.shutdown, "schedule", side_effect=TimeoutError("deadline missed")):
            path = Path(directory) / "partial"
            path.write_text('{"frequency":')
            row = capture.trial("unused", path, "none", 0)
            self.assertEqual(row["verdict"], {"error": "deadline missed"})
            self.assertEqual(row["trace_error"], "unreadable snapshot")
            self.assertEqual(locate(row), "inconclusive")

    def test_lean_examples_match_recorded_offsets(self):
        proof = (HERE / "Grace.lean").read_text()
        for path in ("pilot.jsonl", "trials.jsonl"):
            row = json.loads((HERE.parent / path).read_text().splitlines()[0])
            host = row["host"]
            for t in (host["callback"], host["readers"][2]["observed"],
                      row["reports"][7][1], row["peers"][2]["eof"]):
                self.assertIn(str(t - row["draining"] - 1800 * MS), proof)

    def test_independent_repeat(self):
        rows = read(HERE / "review.jsonl", True)
        self.assertEqual(Counter((r["arm"], locate(r)) for r in rows),
                         Counter({("hold", "resume"): 4, ("detail", "pass"): 2,
                                  ("detail", "report"): 1, ("detail", "report order"): 1}))
        # A complete trailer report did not imply an exchange completed.
        first = rows[0]
        a, b, c = first["host"]["readers"]
        self.assertEqual((a["outcome"], b["outcome"], c["outcome"]),
                         ("BodyTimeout", "Cancelled", "Cancelled"))
        self.assertLess(first["peers"][1]["sends"][1][1], first["host"]["callback"])
        self.assertLess(first["host"]["callback"], b["observed"])
        self.assertIsNone(observe(first))
        first["peers"][2]["eof"] = first["rejected"]
        with self.assertRaisesRegex(ValueError, "continued"):
            locate(first)

    def test_report_receipt_can_precede_print_return(self):
        row = read(HERE / "review.jsonl", True)[3]
        reader = row["host"]["readers"][2]
        self.assertLess(row["reports"][7][1], reader["printed"])
        self.assertEqual(locate(row), "report")
        reader["printing"] = row["draining"] + 2100 * MS + 1
        self.assertEqual(locate(row), "print")
