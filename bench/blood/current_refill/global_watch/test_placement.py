"""Preserve the split deadline and reject mismatched or missing CPU controls."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import placement


class Placement(unittest.TestCase):
    def test_order(self):
        for reverse in (True, False):
            pairs = list(placement.dispatch.order(reverse, placement.PINS))
            for traced in (False, True):
                names = [n for n, trace in pairs if trace is traced]
                self.assertEqual(names[:6], names[6:][::-1])
                self.assertCountEqual(names[:6], [f"{m}-{n}" for n in (1, 2, 4)
                                                  for m in ("shared", "separate")])
                for first, second in zip(names[::2], names[1::2], strict=True):
                    self.assertEqual(first[-1], second[-1])
                    self.assertNotEqual(first, second)

    def test_measurements(self):
        masks = {"client": [[0]], "server": [[1]]}
        info = dict(before=masks, after=masks, cpu_max="400000 100000",
                    cpu_delta=dict.fromkeys(placement.COUNTERS, 1))
        placement.validate("separate-1", info)
        for when, actor, wrong in (("before", "client", [[0, 1]]), ("after", "server", [[0], [1]])):
            with self.assertRaisesRegex(ValueError, "placement"):
                placement.validate("separate-1", {**info, when: {**masks, actor: wrong}})
        info["cpu_delta"]["nr_throttled"] = -1
        with self.assertRaisesRegex(ValueError, "counters"):
            placement.validate("separate-1", info)

    def test_replay_rejects(self):
        with gzip.open(Path(__file__).with_name("placement.jsonl.gz"), "rt") as stream:
            rows = list(map(json.loads, stream))
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "rows.gz"
            for mutation, reason in ((dict(waiter_ms=1000, passed=True), "deadline"),
                                     (dict(sha256="different"), "wrong arm"),
                                     (dict(failure="no listener"), "failed trial")):
                with gzip.open(file, "wt") as out:
                    for row in [dict(rows[0], **mutation), *rows[1:]]:
                        print(json.dumps(row), file=out)
                with self.assertRaisesRegex(ValueError, reason):
                    placement.replay(file, False)
