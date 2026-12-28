"""A stamp cannot replace verification, or identify a seat by itself."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import waiter_receipt as receipt
from .test_armed_tail import HERE, MODEL, VIGIL

LIMIT = receipt.dispatch.LIMIT


def source(reverse):
    return HERE / ("waiter-receipt-reverse.jsonl.gz" if reverse else "waiter-receipt.jsonl.gz")


def rows(reverse=False):
    return list(receipt.tail.seat.records(source(reverse), reverse, receipt.tail.capture.PINS))


class WaiterReceipt(unittest.TestCase):
    def test_deadline(self):
        for reverse, expected in (
            (False, ["lateSuffix"] * 4 + ["lateReceipt", "timely"]),
            (True, ["timely", "timely", "lateSuffix", "timely", "lateSuffix", "lateSuffix"]),
        ):
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp) / "judged.trace"
                self.assertEqual(receipt.replay(source(reverse), reverse, trace), 1)
                check = subprocess.run([VIGIL, "judge", MODEL, trace, "--unit", "ms"], text=True,
                                       capture_output=True, timeout=30)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                self.assertEqual(check.stdout.count("violates admission (as recorded)"), 2)
            self.assertEqual([receipt.grade(receipt.vector(*r)) for r in rows(reverse)], expected)

    def test_latency_bounds(self):
        for row, parts, view in rows() + rows(True):
            _, _, write, lo, hi, verified = receipt.vector(row, parts, view)
            begin, end, size, _ = row["trace"]["waiter"]["receipt"]["reads"][0]
            self.assertEqual(size, 88)
            self.assertLess(begin, lo)
            self.assertLess(hi, end)
            if view:
                self.assertGreater(end - hi, hi - write)
        _, first, _, lo, hi, _ = receipt.vector(*rows()[4])
        self.assertEqual((lo - first, hi - first), (992794, 993695))

    def test_late_verification(self):
        # Hold the packet and its read fixed. Delay only the verification clock.
        row, parts, view = rows(True)[3]
        waiter = row["trace"]["waiter"]
        start, first, _, lo, hi, _ = receipt.vector(row, parts, view)
        self.assertLess(hi, start + LIMIT)
        self.assertIsNone(view)
        for delta, expected in ((-1, "timely"), (0, "lateCheck")):
            at = start + LIMIT + delta
            self.assertEqual(receipt.grade((start, first, first, lo, hi, at)), expected)
        self.assertLess(waiter["received"], start + LIMIT)

    def test_boundaries(self):
        start = 9_876_543_210
        d = start + LIMIT
        vectors = [(start, start, start, d-1, d-1, d-1),
                   (start, start, start, d-1, d-1, d),
                   (start, start, start, d-1, d, d),
                   (start, start, start, d, d, d),
                   (start, d, d, d, d, d)]
        receipt.cross_check(vectors)
        self.assertEqual(list(map(receipt.grade, vectors)),
                         ["timely", "lateCheck", "uncertain", "lateReceipt", "lateSuffix"])
        with self.assertRaisesRegex(ValueError, "order"):
            receipt.grade((start, start, start, d, d-1, d))

    def test_wrong_stamp(self):
        row, parts, view = rows()[1]
        original = row["trace"]["waiter"]
        _, _, write, *_ = receipt.vector(row, parts, view)
        for change, reason in (("port", "identity"), ("extra", "single"), ("missing", "single"),
                               ("early", "outside"), ("late", "outside"), ("offset", "offsets"),
                               ("end", "read clocks")):
            waiter = deepcopy(original)
            sample = waiter["receipt"]
            reads = sample["reads"]
            if change == "port":
                sample["port"] = view.port
            elif change == "extra":
                reads.append(reads[0])
            elif change == "missing":
                reads.clear()
            elif change == "offset":
                sample["after"][1] += LIMIT
            elif change == "end":
                reads[0][1] = waiter["received"] + 1
            else:
                low, high = receipt.stamps.offsets(sample["before"], sample["after"])
                reads[0][3] = write + low - 1 if change == "early" else reads[0][1] + high + 1
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                receipt.interval(waiter, write)
