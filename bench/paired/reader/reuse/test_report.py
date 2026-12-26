import gzip
import json
from copy import deepcopy
from unittest import TestCase

from .report import HERE, recount, validate
from .run import schedule


class ReaderObservations(TestCase):
    def test_previous_use(self):
        rows = [[0, 1, 2, 1], [0, 2, 2, 0], [1, 1, 1, 1], [0, 2, 1, 1]]
        counts = recount(rows)
        self.assertEqual(counts["distinct"], 2)
        self.assertEqual(counts["same"], 1)
        self.assertEqual(counts["other"], 1)
        self.assertEqual(counts["registrations"], 3)
        self.assertEqual(counts["migrated"], 2)

    def test_impossible_observations(self):
        for bad in ([1, 1, 1, 1], [0, 1, 2, 0], [0, 1, 1, 2], [0, 0, 1, 1], [False, 1, 1, 0]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recount([bad])

    def test_launch(self):
        key = next(schedule())
        with gzip.open(HERE / "first/waves.jsonl.gz", "rt") as rows:
            stock = json.loads(next(rows))
        list(validate(stock, key))
        for field in ("calls", "registrations", "same", "other", "migrated", "completed", "distinct"):
            row = deepcopy(stock)
            row["probes"][0][field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(validate(row, key))
        for field in ("connections", "replies", "lanes", "waves"):
            row = deepcopy(stock)
            row[field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(validate(row, key))
        stock["pooled"] = False
        with self.assertRaisesRegex(ValueError, "reuse in default"):
            list(validate(stock, (*key[:-1], False)))
