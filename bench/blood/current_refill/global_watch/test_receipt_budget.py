"""Keep the Linux controls and reject inconsistent packet or worker clocks."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import unittest

from tests.server.admission.receive_stamps import control
from . import receipt_budget as receipt

HERE = Path(__file__).parent


class ReceiptBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(HERE / "receipt-budget.jsonl.gz", "rt") as stream:
            cls.rows = list(map(json.loads, stream))

    def test_controls(self):
        rows = json.loads((HERE / "receipt-controls.json").read_text())
        for row, case in zip(rows, control.CASES, strict=True):
            control.check(row, case)

    def test_order(self):
        self.assertEqual(receipt.replay(HERE / "receipt-budget.jsonl.gz", False), 0)
        self.assertEqual([receipt.earlier(receipt.join(r)[0])[0] for r in self.rows], [312, 312, 311])

    def test_reverse(self):
        path = HERE / "receipt-budget-reverse.jsonl.gz"
        self.assertEqual(receipt.replay(path, True), 1)
        with gzip.open(path, "rt") as stream:
            rows = list(map(json.loads, stream))
        self.assertEqual([r["passed"] for r in rows], [False, True, True])
        self.assertEqual([receipt.earlier(receipt.join(r)[0])[0] for r in rows], [312, 312, 311])

    def test_incompatible_clocks(self):
        row = deepcopy(self.rows[0])
        t = row["trace"]
        lo, hi = receipt.stamps.offsets(t["before"], t["after"])
        self.assertLess(lo, hi)
        first = t["clients"][0]
        packets = t["packets"][str(first["port"])]
        spans = receipt.service.correlate(row)[0][1]
        for i, endpoint in enumerate((lo, hi)):
            verified = first["verified"][i]
            write = verified - spans[i][4]
            packets[i+1] = (write if i == 0 else verified) + endpoint
            # Each would pass in isolation, at opposite extremes.
            receipt.stamps.bounds(t["before"], t["after"], packets[i+1], write, verified)
        with self.assertRaisesRegex(ValueError, "no common offset"):
            receipt.join(row)

    def test_receipt(self):
        for error in ("clock", "missing", "shift", "reconnect", "waiter", "mark"):
            row = deepcopy(self.rows[0])
            trace = row["trace"]
            packets = trace["packets"]
            first = packets[str(trace["clients"][0]["port"])]
            if error == "clock":
                trace["after"][1] += 1_000_000
            elif error == "missing":
                first.pop()
            elif error == "shift":
                first[2] = first[1]
            elif error == "reconnect":
                next(values for values in packets.values() if not values).append(first[-1])
            elif error == "waiter":
                packets[str(trace["waiter"]["port"])] = [first[0]]
            else:
                row["marks"].pop()
            with self.subTest(error=error), self.assertRaises(ValueError):
                receipt.join(row)
