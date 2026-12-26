"""Exercise the interpreter setting without running a server or opening sockets."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import run


class Schedule(unittest.TestCase):
    def test_balance(self):
        # Across four blocks each case and interval occupies every position once.
        rows = list(run.schedule())
        self.assertEqual(len(rows), 16)
        cells = {(case, us) for case in ("observed", "pipelined") for us in (5000, 1000)}
        for position in range(4):
            self.assertEqual({(case, us) for _, case, us in rows[position::4]}, cells)
        for block in range(1, 5):
            group = rows[4 * (block - 1):4 * block]
            self.assertEqual({(case, us) for _, case, us in group}, cells)
            for name, case, us in group:
                self.assertEqual(name, f"{block}-{case}-{us}")
            self.assertEqual(group[0][1], group[1][1])
            self.assertEqual(group[2][1], group[3][1])


class Launch(unittest.TestCase):
    def setUp(self):
        self.addCleanup(sys.setswitchinterval, sys.getswitchinterval())
        # A nondefault entry setting detects restoration to a hard-coded 5 ms.
        sys.setswitchinterval(0.0025)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.busy = self.enterContext(patch.object(run.receipt, "busy", autospec=True))

    def launch(self, us=1000):
        run.launch(self.root / str(us), self.root / "app", self.root / "hook", 7, True, us)

    def record(self, us):
        return json.loads((self.root / str(us) / "switch.json").read_text())

    def test_effective_values(self):
        def observe(folder, app, hook, server, split):
            folder.mkdir()
            self.assertEqual(sys.getswitchinterval(), us / 1_000_000)
            self.assertEqual((app, hook, server, split), (self.root / "app", self.root / "hook", 7, True))

        self.busy.side_effect = observe
        for us in (1000, 5000):
            with self.subTest(us=us):
                self.launch(us)
                self.assertEqual(sys.getswitchinterval(), 0.0025)
                data = self.record(us)
                self.assertEqual(data, dict(requested_us=us, before_us=us, after_us=us, restored_us=2500))
        self.assertEqual(self.busy.call_count, 2)

    def test_ignored_setting(self):
        with patch.object(sys, "setswitchinterval"), self.assertRaises(ValueError):
            self.launch()
        self.busy.assert_not_called()
        self.assertEqual(sys.getswitchinterval(), 0.0025)

    def test_interval_drift(self):
        def drift(folder, *args):
            folder.mkdir()
            sys.setswitchinterval(0.005)

        self.busy.side_effect = drift
        with self.assertRaises(ValueError):
            self.launch()
        self.busy.assert_called_once()
        self.assertEqual(sys.getswitchinterval(), 0.0025)
        self.assertEqual(self.record(1000)["after_us"], 5000)

    def test_interrupted(self):
        for us, error in ((1000, RuntimeError()), (5000, KeyboardInterrupt())):
            with self.subTest(us=us):
                def interrupt(folder, *args):
                    folder.mkdir()
                    self.assertEqual(sys.getswitchinterval(), us / 1_000_000)
                    raise error

                self.busy.side_effect = interrupt
                with self.assertRaises(type(error)) as caught:
                    self.launch(us)
                self.assertIs(caught.exception, error)
                self.assertEqual(self.record(us)["restored_us"], 2500)
                self.assertEqual(sys.getswitchinterval(), 0.0025)

    def test_ignored_restoration(self):
        original = sys.setswitchinterval

        def ignore_restore(value):
            if value != 0.0025:
                original(value)

        self.busy.side_effect = lambda folder, *args: folder.mkdir()
        with patch.object(sys, "setswitchinterval", ignore_restore), self.assertRaises(ValueError):
            self.launch()
        self.busy.assert_called_once()
        self.assertEqual(self.record(1000)["restored_us"], 1000)
