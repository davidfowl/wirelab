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
