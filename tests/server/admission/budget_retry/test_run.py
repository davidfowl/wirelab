"""Distinguish failing the policy from failing to exercise the intended schedule."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from tests.server.admission.budget_retry.run import HERE, replay, violations


def rows():
    return list(map(json.loads, (HERE / "results.jsonl").read_text().splitlines()))


class Checks(unittest.TestCase):
    def check(self, records):
        with tempfile.TemporaryDirectory() as work, redirect_stdout(io.StringIO()):
            path = Path(work) / "cases.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in records))
            replay(path)

    def test_accounting_can_miss_refusal(self):
        self.check(rows())
        correct, mutant = rows()[1], rows()[5]
        self.assertEqual(violations(mutant["wire"], False), ["unnecessary refusal"])
        self.assertEqual(violations(correct["wire"], False), [])
        data = rows()
        data[1]["wire"].update(first=503, remaining=2, calls=1)
        with self.assertRaisesRegex(ValueError, "unnecessary refusal"):
            self.check(data)

    def test_incomplete_history(self):
        data = rows()
        for broken in (data[:-1], data + data[:1], data[::-1]):
            with self.assertRaises(ValueError):
                self.check(broken)

    def test_second_loss_matters(self):
        for key, value in (("release", False), ("events", rows()[1]["events"])):
            data = rows()
            data[3][key] = value
            with self.assertRaises(ValueError):
                self.check(data)

    def test_spurious_success_and_wrong_refund(self):
        for key, value in (("first", 100), ("second", 503), ("remaining", 4),
                           ("attempts", 2), ("calls", True), ("final", 7)):
            data = rows()
            data[0]["wire"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check(data)

    def test_mutant_must_be_a_different_library(self):
        data = rows()
        for row in data:
            row["hashes"] = data[0]["hashes"]
        with self.assertRaisesRegex(ValueError, "different library"):
            self.check(data)
