from copy import deepcopy
import csv
from io import BytesIO
import json
from itertools import product
import time
import unittest

from bench.library import date, exchange
from .report import HERE, controls, gates, replay
from .run import BODIES, MODES, SIZES, packets, schedule


class Replies(unittest.TestCase):
    def test_unique_cells(self):
        self.assertEqual(len(set(schedule())), 60)
        self.assertCountEqual(schedule(), product(range(1, 6), SIZES, ("borrow", "borrow2", "cache", "cache2")))

    def test_width_and_choices(self):
        for kind, size in SIZES.items():
            batch = packets(kind)
            wrong = packets(kind, True)
            self.assertEqual(len(batch), 64)
            self.assertEqual(sum(a != b for a, b in zip(batch, wrong)), 0 if kind == "short" else 10)
            for i, (wire, reply, last) in enumerate(batch):
                self.assertEqual(last, i == 63)
                self.assertEqual(b"Connection: close" in wire, last)
                self.assertEqual(wire.count(b"\r\n") - 2, 1 + last if kind == "short" else 50)
                self.assertEqual(len(reply), size)
                self.assertEqual(reply[:3], BODIES[0 if kind == "short" else i % 6])
                if size == 65536:
                    self.assertEqual(reply[3:], (bytes(range(256)) * 256)[3:])

    def test_alias_is_observable(self):
        lines = (HERE / "controls.txt").read_text().splitlines()
        controls(lines)
        pieces = lines[-1].split()
        # Same number of errors but the wrong body, a count alone would miss it.
        correct = lines[-2].split()[-1]
        n = correct.index("4")
        pieces[-1] = pieces[-1][:n] + "2" + pieces[-1][n + 1:]
        self.assertEqual(sum(x != y for x, y in zip(correct, pieces[-1])), 4)
        lines[-1] = " ".join(pieces)
        with self.assertRaisesRegex(ValueError, "wrong response"):
            controls(lines)

    def test_object_cost(self):
        with (HERE / "objects.csv").open() as stream:
            cases = product((3, 65536), MODES, (64, 1, 6, 7, 8, 64, 4096))
            for i, (row, case) in enumerate(zip(csv.reader(stream), cases, strict=True)):
                size, mode, count, setup, calls = row
                self.assertEqual((int(size), mode, int(count)), case)
                if mode == "cache":
                    self.assertEqual((int(setup), int(calls)), (632 if i == 7 else 552, 0))
                else:
                    self.assertEqual((int(setup), int(calls)), (0, 72 * int(count)))

    def test_strict_spread(self):
        self.assertTrue(gates([89, 90], [100, 109]))
        self.assertFalse(gates([89, 90], [100, 110]))
        self.assertFalse(gates([80, 91], [100, 101]))

    def test_client_rejects_wrong_bytes_at_either_size(self):
        for kind in ("wide", "large"):
            correct = packets(kind)[4][1]
            wrong = packets(kind, True)[4][1]
            now = int(time.time())
            head = (b"HTTP/1.1 200 OK\r\nDate: " + date(now) + b"\r\nContent-Length: " +
                    str(len(correct)).encode() + b"\r\n\r\n")
            exchange(BytesIO(head + correct), "C#", now, False, correct)
            with self.assertRaises(AssertionError):
                exchange(BytesIO(head + wrong), "C#", now, False, correct)


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))

    def test_complete(self):
        self.assertEqual(len(replay(self.rows)), 60)

    def test_abbreviated(self):
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])
        with self.assertRaisesRegex(ValueError, "order"):
            replay(self.rows[::-1])

    def test_relabelled_duplicate(self):
        rows = deepcopy(self.rows)
        rows[1] = dict(rows[0], name=rows[1]["name"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            replay(rows)

    def test_criteria(self):
        for key, value in (("connections", 63), ("warm", 0), ("size", 4), ("allocated", 0),
                           ("clients", []), ("cpu_ns", 0), ("fresh", [64, 0, 0, 0]),
                           ("pins", {}), ("kind", "wide")):
            rows = deepcopy(self.rows)
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(rows)

    def test_consistent_digest_rewrite_still_passes(self):
        rows = deepcopy(self.rows)
        for row in rows:
            row["pins"]["Http11.dll"] = "0" * 64
        self.assertEqual(len(replay(rows)), 60)
