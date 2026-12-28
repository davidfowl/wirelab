"""Offline controls for the three-setting comparison."""
from copy import deepcopy
from fractions import Fraction
from unittest import TestCase

from . import inputs, report, run


class Design(TestCase):
    def test_position(self):
        orders = list(run.schedule(False))
        self.assertEqual(len(set(orders)), 36)
        for arm in (*run.ARMS, "repeat"):
            self.assertEqual(sum(i % 9 for i, (_, a) in enumerate(orders) if a == arm), 16)
        self.assertEqual(run.key("repeat", False), run.key("stock", False))
        for name in inputs.NAMES:
            self.assertEqual(run.key(name, False), run.key(name + "2", False))
            self.assertNotEqual(run.settings(name), run.settings(name + "2"))

    def test_contributions(self):
        self.assertEqual(report.contributions(list(range(8))), [24, 12, 6])
        self.assertEqual(report.contributions([1] * 7 + [0]), [-2, -2, -2])
        # A benefit present only with *both* app and library is split
        # equally between those changes, regardless of budget.
        self.assertEqual(report.contributions([3] * 6 + [1, 1]), [-6, -6, 0])

    def test_strict_memory_and_paired_ratios(self):
        def point(end, cpu, rate):
            return dict(end=end, empty=50, cpu=cpu, rate=rate)
        groups = [[point(10, 10, 100), point(9, 10, 101), point(11, 10, 100)] for _ in range(4)]
        verdict = report.compare(groups)
        self.assertEqual(verdict["end"], (Fraction(-1, 7), True))
        self.assertEqual(verdict["empty"], (0, False))
        self.assertEqual(verdict["cpu"], (0, True))
        self.assertEqual(verdict["rate"], (Fraction(1, 100), True))
        groups[0][1]["end"] = 10
        self.assertFalse(report.compare(groups)["end"][1])

    def test_unrounded_decision(self):
        for key, value in (("rate", 999999), ("scheduled", 1000001)):
            groups = [[{key: x} for x in (1000000, value, 1000000)] for _ in range(4)]
            self.assertFalse(report.compare(groups)[key][1])


class Evidence(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = report.read(report.HERE / "trials.jsonl")
        _, cls.probes = report.read(report.HERE / "probe.jsonl")

    def test_complete(self):
        rows, windows = report.load(report.HERE)
        self.assertEqual(len(rows), 44)
        self.assertEqual(len(windows), 132)
        self.assertEqual(sum(g["checked"] for g in windows if g["batch"]), 1_728_000)
        self.assertEqual(sum(g["checked"] for g in windows if not g["batch"]), 384_000)
        self.assertEqual(report.ALL, 54_000)

    def test_artifacts(self):
        for path, other in (("library/Store", "stock/Store"), ("library/Http11.dll", "stock/Http11.dll"),
                            ("stock/Probe", "stock/Store")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                pins = self.pins.copy()
                pins[path], pins[other] = pins[other], pins[path]
                inputs.validate(pins)

    def test_invalid_capture(self):
        for label, mutate in (
            ("partial schedule", lambda rows: rows.pop()),
            ("substitute timing", lambda rows: rows[0].update(binary=self.pins["stock/Probe"])),
            ("wrong GC", lambda rows: rows[1].update(settings={})),
            ("short drain", lambda rows: rows[0].update(quiet_ns=249999999)),
            ("premature sample", lambda rows: rows[0]["empty"].update(peers=1)),
            ("missing group", lambda rows: rows[0]["cycles"].pop()),
            ("overlap", lambda rows: rows[0]["cycles"][0]["drained"].update(peers=1)),
            ("extra pause", lambda rows: rows[0]["cycles"][0].update(collected={})),
            ("missing sweep", lambda rows: rows[0]["cycles"][0].update(final_checked=999)),
            ("copied group", lambda rows: rows[0]["cycles"].__setitem__(1, rows[0]["cycles"][0])),
            ("wrong CPU", lambda rows: rows[0].update(total_cpu_ns=1)),
            ("lost client", lambda rows: rows[0]["cycles"][2].update(client_cpu_ns=0)),
            ("missing wave", lambda rows: rows[0]["cycles"][1]["progress"].pop()),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                mutate(rows)
                report.validate(self.pins, rows, False, set())

    def test_no_serial_predecessor(self):
        # With one sender per connection the lane bound forces behind=0.
        with self.assertRaisesRegex(ValueError, "sender progress"):
            report.parent.partition([0, 2, 0, 0, 998, 1], 0, 50_000_001, 1, 1000)

    def test_probe(self):
        probes = deepcopy(self.probes)
        probes[1]["config"]["GCGen0MaxBudget"] = 200 * 2**20
        with self.assertRaisesRegex(ValueError, "Gen0 budget"):
            report.validate(self.pins, probes, True, set())

    def test_confirmation(self):
        pins, rows = report.read(report.HERE / "confirm.jsonl")
        self.assertEqual(pins, self.pins)
        windows = report.validate(pins, rows, False, set(), confirm=True)
        self.assertEqual(sum(g["checked"] for g in windows), 1_728_000)
        for lanes in (4, 1000):
            orders = {tuple(r["arm"] for r in rows if r["batch"] == n and r["cycles"][0]["senders"] == lanes)
                      for n in range(1, 7)}
            self.assertEqual(len(orders), 6)
        rows[0]["cycles"][0]["senders"] = 1000
        with self.assertRaisesRegex(ValueError, "workload"):
            report.validate(pins, rows, False, set(), confirm=True)
