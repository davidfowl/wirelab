from copy import deepcopy
import unittest

from .report import HERE, quiet, read, rotations, reachability
from .run import messages, PATTERNS


class Reuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = read(HERE, "trials")
        cls.memory = read(HERE, "quiet")
        cls.tables, cls.pins = rotations(cls.rows)

    def test_every_reply(self):
        self.assertEqual(len(self.rows), 144)
        self.assertEqual(sum(r["all"][0] for r in self.rows), 589824)
        self.assertEqual(len(quiet(self.memory, self.pins)["live"]), 4)
        for size in (3, 65536):
            packets = messages(size, PATTERNS["change"])
            self.assertEqual(len({body for _, body, _ in packets}), 4)
            for i, (wire, body, final) in enumerate(packets):
                path, host = wire.split()[1], wire.split()[4]
                self.assertIn(path, (b"/control/links", b"/control/Links"))
                self.assertIn(host, (b"example.org", b"example.net"))
                n = 2 * (path == b"/control/Links") + (host == b"example.net")
                self.assertEqual(body, bytes((n + j) % 256 for j in range(size)))
                self.assertEqual(final, i == 63)
                self.assertEqual(b"Connection: close" in wire, final)

    def test_order_and_presence(self):
        for bad in (self.rows[1:], self.rows[:1] + self.rows,
                    [self.rows[1], self.rows[0], *self.rows[2:]]):
            with self.assertRaises(ValueError):
                rotations(bad)

    def test_cross_pattern_switch(self):
        rows = deepcopy(self.rows)
        for row in rows:
            if row["pattern"] == "change":
                row["pins"]["Paired.dll"] = "a"*64
        with self.assertRaisesRegex(ValueError, "pattern build"):
            rotations(rows)

    def test_retention(self):
        for key, value in (("resumed", 9999), ("wait_ns", 249999999), ("name", "shared"), ("pins", {})):
            rows = deepcopy(self.memory)
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                quiet(rows, self.pins)

    def test_weak_samples(self):
        rows = read(HERE, "weak")
        reachability(rows, self.pins)
        for row in rows:
            self.assertEqual(row["held"], [128, 128, 128])
            self.assertEqual(row["changed"], [128, 0, 0])
            self.assertEqual(row["closed"], [128, 0, 0])
        with self.assertRaises(ValueError):
            reachability(rows[:-1], self.pins)
        rows[0]["held"][1] = 129
        with self.assertRaisesRegex(ValueError, "weak samples"):
            reachability(rows, self.pins)

    def test_limits_of_summary_counters(self):
        rows = deepcopy(self.rows)
        rows[1]["allocated"] += 500
        self.assertNotEqual(self.tables, rotations(rows)[0])
        memory = deepcopy(self.memory)
        memory[2]["quiet"]["live"] += 500
        self.assertNotEqual(quiet(self.memory, self.pins), quiet(memory, self.pins))
