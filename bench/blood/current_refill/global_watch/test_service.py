"""Reject a mismatched timeline while allowing overlapped observations."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import unittest

from . import service


class Service(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(Path(__file__).with_name("service.jsonl.gz"), "rt") as stream:
            next(stream)
            cls.sample = json.loads(next(stream))

    def test_observed_overlap(self):
        results = service.correlate(self.sample)
        self.assertEqual([len(spans) for _, spans in results], [40]*8)
        self.assertEqual(sum(x[-1] for _, spans in results for x in spans), 23)
        observed, prep, worker, all_gone = service.budgets(results, self.sample["trace"])
        self.assertTrue(observed > prep > worker > all_gone > service.dispatch.LIMIT)

    def test_identity(self):
        for change in ("missing", "duplicate", "two", "negative", "early"):
            row = deepcopy(self.sample)
            marks = row["marks"]
            index = next(i for i, mark in enumerate(marks) if mark.split()[2] == "1")
            fields = marks[index].split()
            if change == "missing":
                marks.pop(index)
            elif change == "duplicate":
                marks.append(marks[index])
            else:
                if change == "two":
                    fields[3] = "2"
                elif change == "negative":
                    fields[7] = str(int(fields[6]) - 1)
                else:
                    fields[4] = fields[0]
                marks[index] = " ".join(fields)
            with self.subTest(change=change), self.assertRaises(ValueError):
                service.correlate(row)

    def test_replay(self):
        for name, reverse in (("service", False), ("service-reverse", True)):
            with self.subTest(name=name):
                self.assertEqual(service.replay(Path(__file__).with_name(name + ".jsonl.gz"), reverse), 1)
