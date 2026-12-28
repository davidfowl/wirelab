from hashlib import sha256
import unittest

from tests.server.admission.handover.window import preimage
from tests.server.admission.handover.window.watch.boundary import function
from ..build import ROOT
from .build import decision
from .replay import HERE, MS, audit, lean, read, review


def changed(mode=2):
    return next(r for r in read(HERE / "repeat.jsonl") if r["mode"] == mode and len(r["arrivals"]) == 3)


class First(unittest.TestCase):
    def test_handover_source(self):
        source = decision(preimage.source(preimage.IDLE))
        self.assertEqual(sha256(function(source, "hand_over").encode()).hexdigest(),
                         "d80a63fc936a559bd2c3fe5c4d06477f4905bd7e2b989fcce8a08fe930bb1bfb")

    def test_ages(self):
        lean([(12, 12 + 100 * MS + delta, delta >= 0) for delta in (-1, 0, 1)])

    def test_recorded(self):
        digests = set()
        for file in ("first.jsonl", "repeat.jsonl"):
            rows = read(HERE / file)
            digests.update(r["sha256"] for r in rows)
            _, traces, failures = review(rows)
            self.assertEqual(failures, [(0, 2, 3), (1, 2, 3)])
            block = [("before", 3, "PABH", False), ("after", 2, "APBH", False),
                     ("after", 3, "APBH", True), ("dispatch", 3, "AHPB", False)]
            self.assertEqual(traces, block + block[::-1])
        self.assertEqual(digests, {"66f7f4692854c7c1a10fbfa351692641cd6c8bbc2f7090a4b86bd0eae0db76a0"})

    def test_unannounced(self):
        row = changed()
        row["arrivals"][0][-1] = False
        with self.assertRaisesRegex(ValueError, "wire disagrees"):
            audit(row, (0, 2, 3), [])

    def test_queue_missing(self):
        row = changed()
        close = next(e for e in row["events"] if e[0] == "H" and e[5] == 8)
        close[7] = 0
        with self.assertRaisesRegex(ValueError, "clock"):
            audit(row, (0, 2, 3), [])

    def test_dispatch_missing(self):
        row = changed(3)
        row["events"].remove(next(e for e in row["events"] if e[0] == "D"))
        with self.assertRaisesRegex(ValueError, "wrong dispatch"):
            audit(row, (0, 3, 3), [])

    def test_reuse_missing(self):
        row = changed()
        row["reused"].pop()
        with self.assertRaisesRegex(ValueError, "missing reuse"):
            audit(row, (0, 2, 3), [])

    def test_impossible_wire_time(self):
        row = changed()
        row["arrivals"][0][3] = row["arrivals"][0][2] + 1
        with self.assertRaisesRegex(ValueError, "clock"):
            audit(row, (0, 2, 3), [])
