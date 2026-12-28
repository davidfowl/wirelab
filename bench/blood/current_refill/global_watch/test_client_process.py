"""Offline controls for the split executor comparison."""
import gzip
import json
from pathlib import Path
import unittest

from . import client_process as study

HERE = Path(__file__).parent


def rows():
    with gzip.open(HERE / "client-process.jsonl.gz", "rt") as stream:
        return list(map(json.loads, stream))


class ClientProcess(unittest.TestCase):
    def test_original_misses(self):
        data = rows()
        self.assertEqual([r["passed"] for r in data], [True, True, True, False, True, False, True, False, True])
        self.assertEqual(study.replay(HERE / "client-process.jsonl.gz", False), 1)
        with self.assertRaisesRegex(ValueError, "order"):
            study.replay(HERE / "client-process.jsonl.gz", True)

    def test_omit_children(self):
        row = rows()[2]
        row["client_cpu_ms"] = row["parent_ms"]
        with self.assertRaisesRegex(ValueError, "CPU"):
            study.score(row, "1", "processes")

    def test_late_release(self):
        row = rows()[2]
        row["trace"]["release"] = row["trace"]["waiter"]["start"] - 199 * study.MS
        with self.assertRaisesRegex(ValueError, "start order"):
            study.score(row, "1", "processes")

    def test_missing_verified_reply(self):
        row = rows()[2]
        row["trace"]["clients"][0]["verified"].pop()
        with self.assertRaisesRegex(ValueError, "verification"):
            study.score(row, "1", "processes")

    def test_duplicate_client(self):
        row = rows()[2]
        clients = row["trace"]["clients"]
        clients[0] = clients[1]
        with self.assertRaises(ValueError):
            study.score(row, "1", "processes")

    def test_limit(self):
        row = rows()[0]
        waiter = row["trace"]["waiter"]
        for offset, expected in ((0, False), (-1, True)):
            waiter["received"] = waiter["start"] + study.dispatch.LIMIT + offset
            row["waiter_ms"] = (study.dispatch.LIMIT + offset) / study.MS
            row["passed"] = expected
            study.score(row, "1", "threads")
            row["passed"] = not expected
            with self.assertRaisesRegex(ValueError, "deadline"):
                study.score(row, "1", "threads")
