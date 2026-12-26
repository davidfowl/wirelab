import json
import unittest

from .report import HERE, LIMIT, classify, validate


def sample():
    return [0, 1, 30_000_001, 30_000_002, LIMIT - 1, LIMIT, 1, LIMIT + 1]


class Restore(unittest.TestCase):
    def test_edges(self):
        record = sample()
        self.assertEqual(classify(record, "restore"), "during")
        record[4:7] = [LIMIT, LIMIT, 0]
        self.assertEqual(classify(record, "restore"), "before-restore")
        record[4:7] = [LIMIT - 2, LIMIT - 1, 1]
        self.assertEqual(classify(record, "restore"), "after-restore")
        record[-1] = LIMIT - 1
        self.assertEqual(classify(record, "restore"), "short")

    def test_wrong_samples(self):
        for index, value in ((1, True), (2, 30_000_002), (3, 1), (4, 0),
                             (5, LIMIT + 2), (6, 2), (6, -1)):
            record = sample()
            record[index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                classify(record, "restore")
        with self.assertRaises(ValueError):
            classify(sample(), "wake")

    def test_saved_windows(self):
        rows = list(map(json.loads, (HERE / "first.jsonl").read_text().splitlines()))
        row = next(r for r in rows if r["name"].endswith("restore") and r["retained"])
        validate(row, "restore")
        last = row["retained"].pop()
        with self.assertRaises(ValueError):
            validate(row, "restore")
        row["retained"].append(last)
        last[-1] = last[2][-1] - 1
        with self.assertRaises(ValueError):
            validate(row, "restore")

    def test_failed_request(self):
        row = dict(before=[0, 0, 0], after=[LIMIT + 2], included=4954, restore_cpu_ns=1, client_cpu_ns=2, replies=5209, failed=1,
                   pauses_at_least_100ms=1, retained=[[0, 2, sample(), 0, LIMIT + 1]],
                   misses=[dict(index=0, number=2, sleep=[0, LIMIT + 1],
                                previous=dict(verified=0, next=LIMIT + 1))])
        self.assertEqual(validate(row, "restore")["during"], 1)
        for bad in (0, 3):
            with self.assertRaises(ValueError):
                validate(dict(row, restore_cpu_ns=bad), "restore")
        row["misses"][0]["previous"]["next"] += 1
        with self.assertRaises(ValueError):
            validate(row, "restore")
