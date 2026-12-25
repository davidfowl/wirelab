"""A successful replay must distinguish the held control from an ordinary reset."""
import json
from pathlib import Path
import unittest

from tests.server.idle_reuse.run import GET, MS, check, events


class IdleReuse(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).with_name("fixture")
        self.clients = {row["mode"]: row for row in json.loads((fixture / "clients.json").read_text())}
        self.traces = {name: events(fixture / "server.log", row["port"]) for name, row in self.clients.items()}

    def test_recording(self):
        for name, row in self.clients.items():
            check(row, self.traces[name])

    def test_late_reset_without_hold_fails(self):
        trace = [r for r in self.traces["held"] if r[1] != "hold"]
        with self.assertRaisesRegex(AssertionError, "unexpected reset"):
            check(dict(self.clients["held"], mode="late20"), trace)

    def test_unread_input_required(self):
        trace = self.traces["held"]
        trace[-2] = (trace[-2][0], "disposing", len(GET) - 1)
        with self.assertRaisesRegex(AssertionError, "held control"):
            check(self.clients["held"], trace)

    def test_extra_dispatch_fails(self):
        trace = self.traces["held"]
        trace.insert(-2, (trace[-2][0], "dispatch", 0))
        with self.assertRaises(AssertionError):
            check(self.clients["held"], trace)

    def test_original_idle_bound(self):
        row = self.clients["passive"]
        row["client"]["end"] = row["client"]["first"] + 13_500 * MS
        with self.assertRaises(AssertionError):
            check(row, self.traces["passive"])

    def test_late_early_control_fails(self):
        row = self.clients["early"]
        row["client"]["attempt"] = row["client"]["first"] + 10_000 * MS
        row["client"]["end"] = row["client"]["attempt"] + MS
        with self.assertRaisesRegex(AssertionError, "missed predeadline"):
            check(row, self.traces["early"])
