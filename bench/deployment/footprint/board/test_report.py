"""TaskBoard archive controls, independent of the live app checks."""
from copy import deepcopy
from unittest import TestCase

from . import report


class Board(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = (*report.factors.read(report.HERE / "confirm.jsonl"),
                    *report.factors.read(report.HERE / "probe.jsonl"))

    def test_schedule(self):
        windows = report.validate(*self.data)
        self.assertEqual(len(windows), 132)
        for width in (4, 1000):
            groups = [g for g in windows if g["senders"] == width]
            self.assertEqual(sum(g["checked"] for g in groups), 1_056_000)
            self.assertEqual(sum(g["final_checked"] for g in groups), 66_000)

    def test_deadline_partition(self):
        # Two of the three queued are behind another request.
        group = dict(senders=4, progress=[[1000, 0, 0, 0, 0, 0], [0, 3, 1, 2, 994, 2]])
        row = dict(arm="stock", cycles=[group])
        self.assertEqual(next(report.deadlines([row])), (4, "stock", 1006, 1003, 1, 2))

    def test_timed_only(self):
        def sample(n):
            return {"gc": {"allocated": n}}

        groups = [dict(warm=sample(100), end=sample(140), checked=10),
                  dict(warm=sample(500), end=sample(560), checked=10)]
        self.assertEqual(report.timed(dict(cycles=groups)), 5)

    def test_builds(self):
        pins, rows, other, probes = self.data
        for key, value in (("client", "a" * 64), ("cached/Http11.dll", "b" * 64),
                           ("cached/Apps.dll", pins["cached/Apps.dll"]), ("stock/Apps.dll", "0" * 64),
                           ("cached/Probe", pins["cached/Store"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.validate(pins, rows, {**other, key: value}, probes)

    def test_invalid_runs(self):
        for name, change in (
            ("missing control", lambda r, p: r.pop()),
            ("changed order", lambda r, p: p.reverse()),
            ("missing reply", lambda r, p: r[0]["cycles"][0].update(checked=15999)),
            ("missing close clock", lambda r, p: r[0]["cycles"][0].update(close_cpu_ns=0)),
            ("overlap", lambda r, p: r[0]["cycles"][0].update(close_cpu_ns=r[0]["total_cpu_ns"])),
            ("probe counter rollback", lambda r, p: p[-1]["cycles"][-1]["before_close"].update(allocated=0)),
        ):
            pins, rows, other, probes = deepcopy(self.data)
            change(rows, probes)
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.validate(pins, rows, other, probes)
