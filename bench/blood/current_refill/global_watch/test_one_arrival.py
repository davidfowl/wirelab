"""A passed waiter cannot conceal an earlier reconnect or extra close."""
import gzip
import json
from pathlib import Path
import unittest

from . import one_arrival as gate

HERE = Path(__file__).parent


class Arrival(unittest.TestCase):
    def test_order(self):
        self.assertEqual(gate.replay(HERE / "one-arrival.jsonl.gz", False), 0)

    def test_boundary(self):
        with gzip.open(HERE / "one-arrival.jsonl.gz", "rt") as stream:
            row = json.loads(next(stream))
        t = row["trace"]
        limit = max(c["verified"][-1] for c in t["clients"])
        self.assertGreater(limit, t["waiter"]["received"])
        replacement, = t["replacements"]
        self.assertLess(replacement[1], t["waiter"]["received"])
        replacement[2] = limit
        gate.outcomes(row)
        replacement[2] -= 1
        with self.assertRaisesRegex(ValueError, "premature reconnect"):
            gate.outcomes(row)

    def test_verdict(self):
        self.assertTrue(gate.accepted(1, True, True))
        for count in (0, 2):
            self.assertFalse(gate.accepted(count, True, True))
        self.assertFalse(gate.accepted(1, False, True))
        self.assertFalse(gate.accepted(1, True, False))
