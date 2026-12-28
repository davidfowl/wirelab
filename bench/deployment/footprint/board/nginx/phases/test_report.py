"""Check phase boundaries per process, even when the tree totals agree."""
from copy import deepcopy
from operator import setitem
from unittest import TestCase

from .. import report as prior
from .capture import HERE
from .report import ledger, verify


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.rows = prior.factors.read(HERE / "trials.jsonl")
        cls.nginx = next(r for r in cls.rows if r["arm"] == "nginx")

    def test_charge_each_phase_once(self):
        self.assertEqual(len(self.rows), 24)
        for row, totals in zip(self.rows, verify(self.rows), strict=True):
            whole = row["total_cpu_ns"]
            costs = []
            for phase in ("setup", "first", "timed", "reuse", "close"):
                spans = (g["spans"][phase] for g in row["cycles"])
                costs.append(sum(sum(end) - sum(start) for start, end in spans))
            self.assertEqual(totals, (whole, *costs, whole - sum(costs)))
            self.assertEqual(costs[2], sum(g["cpu_ns"] for g in row["cycles"]))
            self.assertEqual(costs[4], sum(g["close_cpu_ns"] for g in row["cycles"]))
            self.assertEqual([p[0] for p in ledger(row)], row["process_cpu_ns"])

    def test_bad_group(self):
        for name, change in (
            ("unaccepted peer", lambda g: g["connected"].update(peers=999)),
            ("lost reuse peer", lambda g: g["reused"].update(peers=999)),
            ("missing snapshot", lambda g: g.pop("connected")),
            ("invalid PSS", lambda g: g["reused"]["pss"].update(Pss=1)),
            ("missing phase", lambda g: g["spans"].pop("first")),
            ("extra phase", lambda g: g["spans"].update(extra=g["spans"]["setup"])),
            ("missing end", lambda g: g["spans"]["setup"].pop()),
            ("short vector", lambda g: g["spans"]["reuse"][1].pop()),
            ("negative clock", lambda g: setitem(g["spans"]["setup"][0], 1, -1)),
            ("boolean clock", lambda g: setitem(g["spans"]["setup"][0], 1, True)),
            ("clock rollback", lambda g: g["spans"]["first"].reverse()),
            ("out of order", lambda g: g["spans"].update(reuse=g["spans"]["first"])),
        ):
            row = deepcopy(self.nginx)
            change(row["cycles"][0])
            with self.subTest(name=name), self.assertRaises(ValueError):
                ledger(row)

    def test_missing_worker_phase(self):
        for phase in ("setup", "first", "reuse"):
            row = deepcopy(self.nginx)
            start, end = row["cycles"][0]["spans"][phase]
            end[1] = start[1]
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                ledger(row)

    def test_worker_charges_do_not_match_spans(self):
        for field in ("process_cpu_ns", "process_close_ns"):
            row = deepcopy(self.nginx)
            clocks = row["cycles"][0][field]
            clocks[1] -= 1
            clocks[2] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                ledger(row)

    def test_overlap_between_groups(self):
        row = deepcopy(self.nginx)
        first, second = row["cycles"][:2]
        # Shift one setup window intact so its first ns overlaps the preceding close.
        start, end = second["spans"]["setup"]
        shift = start[1] - first["spans"]["close"][1][1] + 1
        start[1] -= shift
        end[1] -= shift
        with self.assertRaises(ValueError):
            ledger(row)

    def test_worker_cannot_borrow_another_process_budget(self):
        row = deepcopy(self.nginx)
        whole = row["process_cpu_ns"]
        charge = sum(ledger(row)[1][1:])
        whole[0] += whole[1] - charge + 1
        whole[1] = charge - 1
        self.assertEqual(sum(whole), row["total_cpu_ns"])
        with self.assertRaises(ValueError):
            ledger(row)

    def test_gap_outside_launch(self):
        # The five sums still fit. Move only the last close past the
        # process budget by adding one gap before it, preserving its cost.
        row = deepcopy(self.nginx)
        first = row["cycles"][0]["spans"]["setup"][0][1]
        start, end = row["cycles"][-1]["spans"]["close"]
        gap = row["process_cpu_ns"][1] - (end[1] - first) + 1
        start[1] += gap
        end[1] += gap
        with self.assertRaisesRegex(ValueError, "phases outside whole clock"):
            ledger(row)
