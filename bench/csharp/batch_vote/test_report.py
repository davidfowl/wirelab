import gzip
import json
import unittest

from .report import HERE, controls, replay


class Replay(unittest.TestCase):
    def setUp(self):
        with gzip.open(HERE / "trials.jsonl.gz", "rt") as stream:
            self.rows = list(map(json.loads, stream))
        self.dispatch = list(map(json.loads, (HERE / "dispatch.jsonl").read_text().splitlines()))
        self.evidence = json.loads((HERE / "handoff.jsonl").read_text())

    def checked(self):
        return controls(self.dispatch, self.evidence, self.rows[0]["ids"])

    def test_all(self):
        self.assertEqual(len(replay(self.rows)), 72)
        self.assertEqual(self.checked(), 16)

    def test_lost_or_changed(self):
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])
        self.rows[1]["ids"]["Store.dll"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "changed build"):
            replay(self.rows)

    def test_clock_window_and_churn(self):
        for field in ("requests", "warm", "watch", "dials", "p99_us"):
            altered = dict(self.rows[0], **{field: 0})
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay([altered, *self.rows[1:]])

    def test_accounting(self):
        for side in ("client", "server"):
            clock = self.rows[0][side]
            clock["cpu_ns"] += 1
            with self.assertRaisesRegex(ValueError, side):
                replay(self.rows)
            clock["cpu_ns"] -= 1

    def test_stall_in_ordinary_build(self):
        self.dispatch[0].update(complete=7, pending=1)
        with self.assertRaisesRegex(ValueError, "stalled"):
            self.checked()

    def test_lost_standby_witness(self):
        for row in self.dispatch:
            row.update(complete=8, pending=0)
        with self.assertRaisesRegex(ValueError, "control missed"):
            self.checked()

    def test_misattributed_early_share(self):
        for key, value in (("mask", 5), ("inline", 0), ("batch", 1), ("ticks", 200001)):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "early handoff"):
                controls(self.dispatch, dict(self.evidence, **{key: value}), self.rows[0]["ids"])
