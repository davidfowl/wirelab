"""Challenge packet identity, a single offset, service clocks and the raw deadline."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import gzip
import json
from pathlib import Path
import socket
import subprocess
import unittest

from . import kernel_round as k, test_eight_split

HERE = Path(__file__).parent


def rows(reverse=False):
    path = HERE / ("kernel-round-reverse.jsonl.gz" if reverse else "kernel-round.jsonl.gz")
    with gzip.open(path) as stream:
        return path, list(map(json.loads, stream))


class KernelRound(unittest.TestCase):
    def test_both_orders(self):
        for reverse, remaining, outside in ((False, 1, 1440), (True, 5, 1428)):
            path, records = rows(reverse)
            self.assertTrue(all(not row["passed"] for row in records))
            test_eight_split.judge(self, records, count=6)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(k.replay(path, reverse), 1)
            values = list(map(json.loads, out.getvalue().splitlines()))
            self.assertEqual(len(values), 6)
            self.assertEqual(sum(v["without_turn"] >= k.dispatch.LIMIT for v in values), remaining)
            self.assertEqual(sum(v["longer_outside"] for v in values), outside)
            marked = [r for r in values if r["arm"] == "marked"]
            self.assertEqual(sum(v["longer_to_call"] for v in marked), 765 if reverse else 803)
            late = [v for v in marked if v["first"] >= k.dispatch.LIMIT]
            self.assertEqual(len(late), 2 if reverse else 3)
            for v in late:
                self.assertGreaterEqual(min(v["without_queue"], v["without_work"]), k.dispatch.LIMIT)
                self.assertEqual(v["without_to_call_high"] < k.dispatch.LIMIT, not reverse)
                self.assertEqual(v["without_to_call_low"] < k.dispatch.LIMIT, not reverse)

    def test_rx(self):
        good = (*k.tx.STAMP_KEY, k.tx.STAMP.pack(1, 2, 0, 0, 0, 0))
        self.assertEqual(k.receive([good], 0), 1000000002)
        bad = (*k.tx.STAMP_KEY, k.tx.STAMP.pack(1, 10**9, 0, 0, 0, 0))
        for msgs, flag in (([], 0), ([good, good], 0), ([bad], 0), ([good], socket.MSG_CTRUNC),
                           ([good], socket.MSG_TRUNC), ([(*k.tx.STAMP_KEY, b"")], 0)):
            with self.assertRaises(ValueError):
                k.receive(msgs, flag)

    def test_identities(self):
        _, records = rows()
        for fault in ("byte", "reversed", "duplicate", "unused", "worker", "stamp"):
            row = deepcopy(records[1])
            trace = row["trace"]
            c = trace["clients"][0]
            port = str(c["port"])
            sent = trace["tx"][port]
            if fault == "byte":
                sent[1][0] -= 1  # Discard the successor G.
            elif fault == "reversed":
                trace["rx"][port][2] = sent[2][1] - 1
            elif fault == "duplicate":
                sent.append(sent[-1])
            elif fault == "unused":
                trace["rx"]["extra"] = []
            elif fault == "worker":
                row["marks"][1] = row["marks"][0]
            else:
                # Move a timestamp into a different response.
                trace["rx"][port][3] = trace["rx"][port][4]
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                k.clocks(row)

    def test_boundaries(self):
        # Each exchange separately admits an offset, but none fits both.
        row = rows()[1][0]
        trace = row["trace"]
        c = trace["clients"][0]
        port = str(c["port"])
        low, high = k.stamps.offsets(trace["before"], trace["after"])
        self.assertLess(low, high)
        trace["tx"][port][1][1] = c["sends"][1] + low
        trace["rx"][port][2] = c["verified"][1] + high
        with self.assertRaisesRegex(ValueError, "common clock"):
            k.clocks(row)
        row["passed"] = True
        with self.assertRaisesRegex(ValueError, "deadline"):
            k.analyze(row)

    def test_lean_strict(self):
        vector = (5, 105, 110, 10)
        k.verify([vector] * 329, (100, 100))
        result = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "KernelRound.lean"],
                                input="5 105 110 10 100 100\n" * 328 + "5 105 110 10 100 101\n",
                                text=True, capture_output=True, timeout=45)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("inconsistent kernel round", result.stderr + result.stdout)
