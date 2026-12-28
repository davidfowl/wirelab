"""Check predecessor identity separately from the absolute clock arithmetic."""
import gzip
import json
import subprocess
import unittest

from . import model, turnover


def lean(*rows):
    return subprocess.run(
        ["lean", "-DwarningAsError=true", "--run", model.HERE / "TurnoverSeat.lean",
         *(",".join(map(str, row)) for row in rows)],
        capture_output=True, text=True, timeout=30)


class TurnoverSeat(unittest.TestCase):
    def test_deadline(self):
        # Flooring absolute endpoints first would fail the one-ns-early row.
        start = 12_345_999_999
        rows = [(start,) * 5 + (start + t,) for t in (0, 999_999_999, 10**9, 10**9 + 1)]
        expected = ["1", "1", "0", "0"]
        for filename in ("turnover.jsonl.gz", "turnover-reverse.jsonl.gz"):
            with gzip.open(model.HERE / filename, "rt") as stream:
                for row in map(json.loads, stream):
                    if row["arm"] == "marked":
                        marks, _, _ = turnover.associate(row)
                        rows.append(tuple(marks[i] for i in (0, 1, 2, 6, 10, -1)))
                        expected.append(str(int(row["passed"])))
        self.assertEqual((len(rows), expected[4:].count("0")), (10, 4))
        result = lean(*rows)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines(), expected)

    def test_bad_clock(self):
        for i in range(5):
            row = list(range(6))
            row[i], row[i+1] = row[i+1], row[i]
            with self.subTest(edge=i):
                result = lean(range(6), row)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unordered turnover marks", result.stderr)
                self.assertFalse(result.stdout)

    def test_schedules(self):
        model.check("safe", module="TurnoverSeat")
        for mode, terms in (
            ("later", ("verified = 2", "previous = <<2, 0, 12>>", "freed = <<1, 2>>")),
            ("overlap", ("verified = 2", "closing = <<1, 2>>", "freed = <<2>>")),
            ("stale", ("seated = {1}", "previous = <<1, 0, 1>>")),
            ("early", ("seated = {1}", "freed = <<>>")),
            ("twice", ("seated = {1, 2}",)),
            ("sender", ("attempts = <<1, 2>>", "seated = {2}", "previous = <<1, 0, 11>>")),
            ("closer", ("closing = <<1, 2>>", "seated = {2}", "previous = <<1, 0, 11>>")),
            ("wrong", ("verified = 2", "seated = {1}", "freed = <<1, 2>>")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="TurnoverSeat")
