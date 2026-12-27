"""The three common binaries and the original workloads must stay comparable."""
from collections import Counter
from itertools import pairwise, permutations
import json
from pathlib import Path
import unittest

from . import pressure
from .compare import ENGINES, orders, validate

HERE = Path(__file__).parent


class Direct(unittest.TestCase):
    def test_balanced_order(self):
        servers = (*ENGINES, "direct")
        rounds = list(orders(True))
        self.assertEqual(len(rounds), 8)
        for block in (rounds[:4], rounds[4:]):
            for column in zip(*block, strict=True):
                self.assertCountEqual(column, servers)
            edges = Counter(edge for row in block for edge in pairwise(row))
            self.assertEqual(edges, Counter(permutations(servers, 2)))

    def test_same_controls(self):
        original = json.loads((HERE / "trials.jsonl").read_text().splitlines()[0])
        manifest, *rows = map(json.loads, (HERE / "direct.jsonl").read_text().splitlines())
        self.assertEqual(original, {k: v for k, v in manifest.items() if k != "direct"})
        validate(manifest, rows)
        with self.assertRaises(ValueError):
            validate(manifest | {"direct": manifest["snapshot"]}, rows)
        for wrong in (rows[:-1], [*rows, rows[-1]], [rows[1], rows[0], *rows[2:]],
                      [rows[0] | {"requests": 1}, *rows[1:]]):
            with self.assertRaises(ValueError):
                validate(manifest, wrong)

    def test_paused_readers(self):
        for name in ("pressure.jsonl", "pressure-repeat.jsonl"):
            with self.subTest(name=name):
                self.check_pressure(name)

    def check_pressure(self, name):
        manifest, *rows = map(json.loads, (HERE / name).read_text().splitlines())
        builds = json.loads((HERE / "direct.jsonl").read_text().splitlines()[0])
        self.assertEqual(manifest, {"current": builds["baseline"], "staged": builds["snapshot"],
                                    "direct": builds["direct"]})
        pressure.validate(manifest, rows)
        for row in rows:
            for pair in row["queues"]:
                self.assertEqual(pressure.incomplete(pair, row["size"]), row["trial"] != 0)
        for change in ({"queues": [[0, -1]] * pressure.READERS}, {"put_ns": [1]},
                       {"settings": [[0, 0]] * pressure.READERS}, {"size": pressure.SIZE}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                pressure.validate(manifest, [rows[0] | change, *rows[1:]])

    def test_queue_bound_counts_consumed_bytes_and_possible_overlap(self):
        remaining = pressure.SIZE - pressure.PREFIX
        self.assertTrue(pressure.incomplete([remaining - 2, 1], pressure.SIZE))
        self.assertFalse(pressure.incomplete([remaining - 1, 1], pressure.SIZE))
        self.assertFalse(pressure.incomplete([remaining, 1], pressure.SIZE))
