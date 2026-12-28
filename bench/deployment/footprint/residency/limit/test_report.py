import os
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from . import config, report, run


class Settings(unittest.TestCase):
    def test_child_only(self):
        key, = config.ENV
        launches = []

        @contextmanager
        def capture(folder, label, probe):
            launches.append((folder, os.getenv(key)))
            yield None, None

        with patch.dict(os.environ, {}, clear=True), patch.object(run, "start", capture):
            for arm in ("stock", "limit", "stock"):
                with run.host(Path(arm), "stock", False):
                    self.assertNotIn(key, os.environ)
        self.assertEqual(launches, [(Path("stock"), v) for v in (None, hex(config.LIMIT), None)])


class Trial(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.turnover.base.read(report.HERE / "trials.jsonl")

    def check(self):
        report.check(self.pins, self.rows)

    def test_complete(self):
        self.check()

    def test_scheduled_regression_stays_visible(self):
        self.assertEqual(report.scheduled_change(self.rows, 1), (59.87, 5))
        self.assertEqual(report.scheduled_change(self.rows, 7), (5.34, 1))

    def test_swapped_limit(self):
        self.rows[1]["config"] = self.rows[0]["config"]
        self.assertRaisesRegex(ValueError, "GC configuration", self.check)

    def test_runtime_disagrees(self):
        self.rows[1]["config"]["TotalAvailableMemoryBytes"] = "0"
        self.assertRaisesRegex(ValueError, "GC configuration", self.check)

    def test_wrong_binary(self):
        self.rows[-1]["binary"] = self.pins["stock/Probe"]
        self.assertRaisesRegex(ValueError, "host", self.check)

    def test_no_repeated_trial(self):
        self.rows[-1]["cycles"] = self.rows[-2]["cycles"]
        self.assertRaisesRegex(ValueError, "replay", self.check)

    def test_full_order_required(self):
        self.rows.pop()
        self.assertRaises(ValueError, self.check)
