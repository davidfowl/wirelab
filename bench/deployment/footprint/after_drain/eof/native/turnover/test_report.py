"""Offline turnover replay and deliberately altered checkpoints."""
from copy import deepcopy
from unittest import TestCase

from . import report


class Turnover(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = report.factors.read(report.HERE / "turnover.jsonl")

    def test_complete(self):
        report.validate(self.pins, self.rows)
        self.assertEqual(len(self.rows), 32)
        self.assertEqual(sum(g["checked"] for r in self.rows for g in r["groups"]), 1_488_000)

    def test_final_group_and_terminal_control(self):
        row = self.rows[0]
        end = row["groups"][-1]["end"]
        natural, forced = row["empty"], row["collected"]
        self.assertEqual(report.metrics(row), [
            end["pss"]["Pss"], end["gc"]["allocated"], end["gc"]["lastCommitted"],
            end["gc"]["collections"][0], natural["pss"]["Pss"], natural["gc"]["used"],
            forced["pss"]["Pss"], forced["gc"]["used"],
            natural["gc"]["collections"][0] - end["gc"]["collections"][0]])

    def test_controls(self):
        for name, change in (
            ("failed launch", lambda r, g: r.update(failed="TimeoutError")),
            ("other probe", lambda r, g: r.update(binary=self.pins["skip/Probe"])),
            ("other order", lambda r, g: r.update(batch=2)),
            ("changed collector", lambda r, g: r["config"].update(GCGen0MaxBudget=2 << 20)),
            ("group omitted", lambda r, g: r["groups"].pop()),
            ("short workload", lambda r, g: g.update(checked=1999)),
            ("lost reuse", lambda r, g: g.update(final_checked=999)),
            ("sample before reuse", lambda r, g: g.update(before_close=g["end"]["gc"])),
            ("sample after drain", lambda r, g: g.update(before_close=g["drained"]["gc"])),
            ("late peer", lambda r, g: r["empty"].update(peers=1)),
            ("early sample", lambda r, g: r.update(quiet_ns=249_999_999)),
            ("no forced control", lambda r, g: r.update(collected=r["empty"])),
        ):
            first = deepcopy(self.rows[0])
            change(first, first["groups"][-1])
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.validate(self.pins, [first, *self.rows[1:]])
        with self.assertRaises(ValueError):
            report.validate(self.pins, self.rows[:-1])
