"""A candidate must use the control executable and report the distinct GC budget."""
from copy import deepcopy
from unittest import TestCase

from . import report
from .capture import run


class Budget(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = report.load(report.HERE)

    def test_unchanged_binary(self):
        for probe in (True, False):
            self.assertEqual(run.key("stock3", probe), run.key("stock", probe))
        self.assertEqual(run.settings("stock3"), {"DOTNET_GCGen0MaxBudget": "0x300000"})
        windows = report.validate(*self.archive)
        self.assertEqual(len(windows), 132)
        self.assertEqual(sum(g["checked"] for g in windows), 2_112_000)

    def test_controls(self):
        for name, edit in (
            ("changed host", lambda r, p: r.update(binary=self.archive[2]["stock/Probe"])),
            ("missing setting", lambda r, p: r.update(settings={})),
            ("ignored setting", lambda r, p: p["config"].update(GCGen0MaxBudget=200 * 2**20)),
            ("old budget", lambda r, p: p["config"].update(GCGen0MaxBudget=2 * 2**20)),
            ("missing reuse", lambda r, p: r["cycles"][2].update(final_checked=999)),
        ):
            pins, rows, other, probes = deepcopy(self.archive)
            r, p = (next(v for v in trials if v["arm"] == "stock3") for trials in (rows, probes))
            edit(r, p)
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.validate(pins, rows, other, probes)
