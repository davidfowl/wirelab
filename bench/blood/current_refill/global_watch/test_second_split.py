"""Retain both waves and reject stale clocks and unfinished departures."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import unittest

from . import second_split as check
from .test_eight_split import HERE, judge


def pairs(reverse=False):
    path = HERE / ("second-split-reverse.jsonl.gz" if reverse else "second-split.jsonl.gz")
    with gzip.open(path, "rt") as stream:
        return path, list(map(json.loads, stream))


class SecondSplit(unittest.TestCase):
    def test_both_orders(self):
        all_waves = []
        for reverse, passes, lost in (
            (False, [0, 2, 3, 6], [None, None, None, None, 31, 39, None, None]),
            (True, [0, 1, 4, 5], [None, None, 26, None, None, None, 33, 38]),
        ):
            path, records = pairs(reverse)
            with redirect_stdout(StringIO()):
                self.assertEqual(check.replay(path, reverse), 1)
            waves = [w for r in records for w in r["waves"]]
            self.assertEqual([i for i, w in enumerate(waves) if w["passed"]], passes)
            self.assertEqual([check.cutoff.inspect(w)[1] for w in waves], lost)
            all_waves.extend(dict(w, name=r["name"]) for r in records for w in r["waves"])
        judge(self, all_waves)

    def test_leftover_connection(self):
        for states in ({"0A": 1, "01": 1}, {"0A": 1, "08": 1}, {"06": 1}, {"0A": 2}):
            record = pairs()[1][0]
            record["boundaries"][1]["states"] = states
            with self.subTest(states=states), self.assertRaisesRegex(ValueError, "not drained"):
                check.inspect(record, "blood")

    def test_short_gap(self):
        record = pairs()[1][0]
        record["boundaries"][1]["at"] = record["waves"][0]["end"] + check.GAP - 1
        with self.assertRaisesRegex(ValueError, "boundary"):
            check.inspect(record, "blood")

    def test_reusing_first_result(self):
        record = pairs()[1][0]
        first, second = record["waves"]
        for key in ("trace", "passed", "waiter_ms"):
            second[key] = first[key]
        check.cutoff.inspect(second)
        with self.assertRaisesRegex(ValueError, "trace outside wave"):
            check.inspect(record, "blood")

    def test_missing_wave(self):
        record = pairs()[1][0]
        record["waves"].pop()
        with self.assertRaisesRegex(ValueError, "missing wave"):
            check.inspect(record, "blood")
