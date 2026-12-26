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
        self.assertEqual(counts["cross_consumer"], 0)

    def test_impossible_observations(self):
        for bad in ([1, 1, 1, 1], [0, 1, 2, 0], [0, 1, 1, 2], [0, 0, 1, 1], [False, 1, 1, 0]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recount([bad])

    def test_extra_initial_registration(self):
        key = next(schedule())
        with gzip.open(HERE / "first/waves.jsonl.gz", "rt") as rows:
            row = json.loads(next(rows))
        fill, _, heads = row["probes"]
        self.assertEqual(fill["calls"], row["replies"])
        self.assertEqual(fill["registrations"], len(heads["samples"]))
        sample = next(s for s in fill["samples"] if not s[3])
        sample[3] = 1
        fill["registrations"] += 1
        with self.assertRaisesRegex(ValueError, "nested reads"):
            validate(row, key)

        # A further inline Fill cannot supply the extra registration when
        # none of the line readers had a backing object.
        fill["calls"] += 1
        fill["completed"] += 1
        with self.assertRaisesRegex(ValueError, "nested reads"):
            validate(row, key)

    def test_missing_line_registration(self):
        with gzip.open(HERE / "first/waves.jsonl.gz", "rt") as rows:
            for line, key in zip(rows, schedule(), strict=True):
                if key == (1, 1, True, False):
                    row = json.loads(line)
                    break
        fill, lines, heads = row["probes"]
        # Each of the 506 backed lines consumed at least one Fill registration.
        # Of the 979 registrations, at most 473 can back an initial Fill.
        self.assertEqual(len(heads["samples"]) - lines["registrations"],
                         fill["registrations"] - len(lines["samples"]))
        sample = next(s for s in lines["samples"] if s[3] and s[1] == s[2])
        sample[3] = 0
        lines["registrations"] -= 1
        with self.assertRaisesRegex(ValueError, "nested reads"):
            validate(row, key)

    def test_missing_nested_reads(self):
        with gzip.open(HERE / "first/waves.jsonl.gz", "rt") as rows:
            for line, key in zip(rows, schedule(), strict=True):
                if key == (1, 1, True, True):
                    row = json.loads(line)
                    break
        fill, lines, _ = row["probes"]
        impossible = row["replies"] + len(lines["samples"]) - 1
        self.assertGreaterEqual(impossible, len(fill["samples"]))
        fill.update(calls=impossible, completed=impossible)
        with self.assertRaisesRegex(ValueError, "nested reads"):
            validate(row, key)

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
