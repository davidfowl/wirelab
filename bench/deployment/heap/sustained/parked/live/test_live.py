import unittest

from .report import PINS, check, read


class Parked(unittest.TestCase):
    def setUp(self):
        self.rows = read()

    def test_graphs(self):
        check(self.rows)
        for row in self.rows:
            if row["phase"] == "open":
                counts = row["continuations"]
                self.assertEqual(counts.get("96", 0), 1000 if row["pin"] == PINS[0] else 0)
                self.assertEqual(counts["448"], 1000)
        for row in self.rows[-2:]:
            o = row["owners"]
            self.assertGreater(o["buffers"], 0)
            self.assertEqual(o["buffers"], o["pooled"])

    def test_socket_objects_are_not_open_connections(self):
        self.rows[-1]["owners"]["disposed"] = 0
        with self.assertRaisesRegex(ValueError, "socket disposal"):
            check(self.rows)

    def test_double_counted_block(self):
        self.rows[-2]["owners"]["inputs"] += 1
        with self.assertRaisesRegex(ValueError, "array accounting"):
            check(self.rows)

    def test_early_disconnect(self):
        self.rows[0]["checked"] -= 1
        with self.assertRaisesRegex(ValueError, "checked GETs"):
            check(self.rows)

    def test_mismatched_library(self):
        self.rows[-1]["library"] = self.rows[0]["library"]
        with self.assertRaisesRegex(ValueError, "build identity"):
            check(self.rows)

    def test_missing_phase(self):
        with self.assertRaisesRegex(ValueError, "order"):
            check(self.rows[:-1])

    def test_wrong_histogram(self):
        self.rows[0]["continuations"]["96"] -= 1
        with self.assertRaisesRegex(ValueError, "continuation sizes"):
            check(self.rows)
