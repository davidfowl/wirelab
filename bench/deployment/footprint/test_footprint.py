from itertools import product
import unittest

from .memory import bounds, mappings, split
from .report import HERE, read, replay, validate


class Attribution(unittest.TestCase):
    def test_partial_ranges(self):
        # Enumerate page residency, including shared pages at half share.
        for size in range(1, 6):
            for weights in product((0, 2, 4), repeat=size):
                for inside in range(size + 1):
                    low, high = bounds(4096 * size, sum(weights), 4096 * inside)
                    self.assertLessEqual(low, sum(weights[:inside]))
                    self.assertGreaterEqual(high, sum(weights[:inside]))

    def test_jit_is_an_overlay(self):
        ranges, pages = mappings([
            "1000-4000 rw-p 0 00:00 0", "Pss: 10 kB",
            "4000-5000 rw-p 0 00:00 0", "Pss: 4 kB",
            "5000-7000 r-xs 0 00:00 0 /memfd:doublemapper (deleted)", "Pss: 6 kB"])
        result = split(ranges, pages, dict(overlaps=[
            dict(i=0, gc=8192, code=0, threads=0), dict(i=1, gc=0, code=0, threads=1),
            dict(i=2, gc=0, code=4096, threads=0)]))
        self.assertEqual(result["parts"], dict(other=4, stackMaps=4, gcLow=6, codeMaps=6))
        self.assertEqual((result["gcUncertain"], result["codeLow"], result["codeHigh"]), (2, 2, 4))

    def test_incomplete_map(self):
        with self.assertRaises(ValueError):
            mappings(["1000-2000 rw-p 0 00:00 0"])

    def test_double_count(self):
        row = dict(i=0, gc=4096, code=0, threads=0)
        with self.assertRaises(ValueError):
            split([(0, 4096)], [("other", 4)], dict(overlaps=[row, row]))


class Evidence(unittest.TestCase):
    def setUp(self):
        self.rows = read(HERE / "trials.jsonl")

    def test_replay(self):
        replay(self.rows)
        for failed in ("pilot", "incomplete"):
            replay(read(HERE / f"{failed}.jsonl"), failed)

    def test_incomplete(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            replay(self.rows[:-1])

    def test_disconnect(self):
        self.rows[-1]["after"]["established"] -= 1
        with self.assertRaisesRegex(ValueError, "socket"):
            replay(self.rows)

    def test_missed_collection(self):
        row = self.rows[-1]
        row["collected"]["collections"] = row["natural"]["collections"]
        with self.assertRaisesRegex(ValueError, "collection"):
            validate(row)

    def test_held_control_fails_ordinary_check(self):
        row = self.rows[-1]
        row["arm"] = "jit-probe"
        with self.assertRaisesRegex(ValueError, "Wire"):
            validate(row)

    def test_ordinary_pool_witness(self):
        row = self.rows[0]
        row["buffers"]["pool"]["count8192"] = 0
        with self.assertRaisesRegex(ValueError, "pool"):
            validate(row)

    def test_missing_wire_objects(self):
        row = self.rows[-1]
        row["buffers"]["wires"] = 0
        with self.assertRaisesRegex(ValueError, "missing objects"):
            validate(row)
