"""Controls for the paired experiment. No sockets or compiler required."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from unittest import TestCase

from . import idle, report, run
from .test_idle import sample


def capture(kind):
    return json.loads(Path(__file__).with_name(kind + ".json").read_text())


class Pair(TestCase):
    def test_schedule(self):
        for kind in ("busy", "idle"):
            data = capture(kind)
            report.check_builds(data)
            report.check_order(kind, data)
            for block in range(1, 5):
                orders = {run.arms(name) for name, *_ in run.schedule(kind) if name.startswith(str(block))}
                self.assertEqual(orders, {("stock", "single") if block % 2 else ("single", "stock")})
            data["stock"]["launches"].pop()
            with self.assertRaises(ValueError):
                report.check_order(kind, data)

    def test_changed_controls(self):
        for key in ("client", "other", "python", "drain_ms", *report.retirement.FILES):
            data = capture("busy")
            settings = data["single"]["settings"]
            if key in settings["builds"]:
                settings["builds"][key] = (data["stock"]["settings"]["builds"]["Http11.dll"]
                                           if key == "Http11.dll" else "f" * 64)
            else:
                settings[key] = -1
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.check_builds(data)

    def test_overlap_or_wrong_order(self):
        for block in (1, 2):
            data = capture("idle")
            index = (block - 1) * 2
            a, b = (data[arm]["launches"][index] for arm in run.ARMS)
            a["server"], b["server"] = b["server"], a["server"]
            with self.assertRaises(ValueError):
                report.check_order("idle", data)

    def test_missing_or_impossible_counters(self):
        for key in ("client_peak_kib", "client_cpu_ns", "peak_rss_bytes", "allocated_bytes"):
            data = capture("busy")
            row = data["single"]["launches"][0]
            (row if key in row else row["server"])[key] = 10**15 if key == "client_cpu_ns" else 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.check_order("busy", data)

    def test_incomplete_keeps_both_reports(self):
        data = capture("idle")
        row = data["stock"]["launches"][0]
        row["waiters"][0]["received"] = None
        row.update(missing=idle.missing(row), **idle.timing(row["waiters"]))
        stream = io.StringIO()
        with redirect_stdout(stream), self.assertRaisesRegex(SystemExit, "incomplete"):
            report.replay("idle", data)
        self.assertIn("single client and server costs", stream.getvalue())
        self.assertEqual(report.timing([row])["accepted"]["count"], 1)
        self.assertEqual(report.timing([row])["verified"]["count"], 0)

    def test_separate_accept_and_receipt(self):
        trace, events = sample()
        waiter = trace["waiters"][0]
        waiter["received"] = waiter["start"] + idle.TARGET
        row = idle.extract(trace, events)
        idle.validate(row, 1, False)
        result = report.timing([row])
        self.assertEqual(result["accepted"]["at_least_1s"], 0)
        self.assertEqual(result["verified"]["at_least_1s"], 1)
        self.assertTrue(idle.failed(row))
