"""Negative controls for the ordinary close comparison."""
from copy import deepcopy
from unittest import TestCase

from . import capture, report


class Native(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = report.factors.read(report.HERE / "confirm.jsonl")

    def test_all_orders_and_counts(self):
        windows = report.validate(self.pins, self.rows)
        self.assertEqual(len(windows), 108)
        self.assertEqual(sum(g["checked"] for g in windows), 1_728_000)
        self.assertEqual(sum(g["final_checked"] for g in windows), 108_000)
        for width in (4, 1000):
            order = [arm for _, arm, lanes in capture.jobs("confirm") if lanes == width]
            rounds = [tuple(order[i:i+3]) for i in range(0, len(order), 3)]
            self.assertEqual(len(set(rounds)), 6)
            for triple in rounds:
                self.assertCountEqual(triple, capture.ARMS)

    def test_controls(self):
        for name, edit in (
            ("missing group", lambda r, g: r["cycles"].pop()),
            ("other executable", lambda r, g: r.update(binary=self.pins["skip/Store"])),
            ("different budget", lambda r, g: r.update(settings={"DOTNET_GCGen0MaxBudget": "0x200000"})),
            ("partial reuse", lambda r, g: g.update(final_checked=999)),
            ("remaining peer", lambda r, g: g["drained"].update(peers=1)),
            ("no close clock", lambda r, g: g.update(close_cpu_ns=0)),
            ("overlap", lambda r, g: g.update(close_cpu_ns=r["total_cpu_ns"])),
            ("wrong width", lambda r, g: g.update(senders=1000)),
            ("short schedule", lambda r, g: g["progress"].pop()),
        ):
            rows = deepcopy(self.rows)
            edit(rows[0], rows[0]["cycles"][0])
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.validate(self.pins, rows)

    def test_same_library(self):
        pins = self.pins.copy()
        pins["skip/Http11.dll"] = pins["stock/Http11.dll"]
        with self.assertRaises(ValueError):
            capture.validate(pins)

    def test_probe_order(self):
        pins, probes = report.factors.read(report.HERE / "probe.jsonl")
        self.assertEqual(len(report.validate(pins, probes, probe=True)), 24)
        g = probes[0]["cycles"][0]
        g["before_close"]["allocated"] = g["drained"]["gc"]["allocated"] + 1
        with self.assertRaises(ValueError):
            report.validate(pins, probes, probe=True)
