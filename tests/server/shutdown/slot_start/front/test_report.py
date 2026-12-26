"""Check completeness and causal order without gating on a wall time threshold."""
import json
from pathlib import Path
from unittest import TestCase

from .report import COLUMNS, checked, cycle


def rows(name):
    return list(map(json.loads, Path(__file__).with_name(name + ".jsonl").read_text().splitlines()))


class Comparison(TestCase):
    def test_captures(self):
        for name, plan in (("first", "first"), ("wave", "wave"), ("pinned", "wave")):
            groups = rows(name)
            list(checked(groups, plan))
            with self.assertRaises(ValueError):
                list(checked(groups[:-1], plan))
            groups[0], groups[1] = groups[1], groups[0]
            with self.assertRaisesRegex(ValueError, "wrong comparison"):
                list(checked(groups, plan))

    def test_publication_must_begin_before_dispatch(self):
        group = next(row for row in rows("wave") if row["arm"] == "wave")
        sample = group["samples"][0]
        sample[COLUMNS.index("publish")] = sample[COLUMNS.index("first")] + 1
        with self.assertRaisesRegex(ValueError, "out of order"):
            cycle("wave", 1, sample)

    def test_reader_and_write_completion_can_race(self):
        group = next(row for row in rows("first") if row["arm"] == "async")
        sample = group["samples"][0]
        for key in ("reply", "written"):
            altered = sample.copy()
            altered[COLUMNS.index(key)] = sample[COLUMNS.index("write")]
            cycle("async", 1, altered)
            altered[COLUMNS.index(key)] -= 1
            with self.assertRaisesRegex(ValueError, "out of order"):
                cycle("async", 1, altered)
