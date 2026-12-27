from collections import Counter
from pathlib import Path
import tempfile
import unittest

from .build import HOST, LIB, instrument
from .check import HERE, check, difference, validate
from .run import ORDERS, schedule


class Paired(unittest.TestCase):
    def test_position_and_drift_controls(self):
        for n in (1, 4):
            orders = [order for order, senders in schedule() if senders == n]
            self.assertEqual(orders, list(ORDERS))
            for position in zip(*orders, strict=True):
                self.assertCountEqual(position, "ABCD")
        for order in ORDERS:
            self.assertEqual(Counter(order), Counter("AABBCCDD"))
            group = [dict(label=k, value=10 + 3*i + (5 if k == "B" else 0))
                     for i, k in enumerate(order)]
            self.assertEqual(difference(group, lambda r: r["value"]), (5, 0))

    def test_curvature_escapes(self):
        # A brief slowdown can mimic an effect while the other block is flat.
        group = [dict(label=k, value=v) for k, v in zip(ORDERS[0], [1, 2, 2, 1, 1, 1, 1, 1], strict=True)]
        self.assertEqual(difference(group, lambda r: r["value"]), (1, 0))

    def test_checks_both_builds(self):
        timed, probes = check(HERE)
        for rows, observed in ((timed, False), (probes, True)):
            with self.assertRaises(ValueError):
                validate(rows[:-1], observed)
            with self.assertRaises(ValueError):
                validate(rows, not observed)
            with self.assertRaises(ValueError):
                validate([rows[1], rows[0], *rows[2:]], observed)
        for delta in (dict(calls=0), dict(outside=1), dict(inner_ns=-1), dict(cpu_ns=1)):
            with self.assertRaises(ValueError):
                validate([probes[0] | delta, *probes[1:]], True)

    def test_temporary_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            instrument(root)
            service = (root / LIB / "application.blood").read_text()
            self.assertEqual(service.count("Handler.observed("), 1)
            self.assertIn("Handler.handle_selected(app, req, selection, mut res)", service)
            host = (root / HOST / "main.blood").read_text()
            self.assertEqual(host.count('b"/stored-body?B"'), 2)
            self.assertNotIn("fn observed(", (HOST / "main.blood").read_text())

    def test_mark_only_inside_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            instrument(root, sentinel=True)
            self.assertEqual((root / LIB / "application.blood").read_bytes(), (LIB / "application.blood").read_bytes())
            host = (root / HOST / "main.blood").read_text()
            self.assertEqual(host.count("fill(app.data.view_of(), false, mut res)"), 1)
            self.assertEqual(host.count("fill(app.data.view_of(), visible, mut res)"), 1)
