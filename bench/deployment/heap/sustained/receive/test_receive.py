"""Protect the paired comparison against mixing runs and losing a checked GET."""
import unittest

from .report import probe, records, small_groups, reconcile


class Receive(unittest.TestCase):
    def setUp(self):
        self.waves = records(probe.HERE / "trials.jsonl")
        self.idle = records(probe.HERE / "idle.jsonl")
        self.calls = records(probe.HERE / "calls.jsonl")
        self.prompt = records(probe.HERE / "prompt.jsonl")

    def test_capture(self):
        rows, _ = reconcile(self.waves, self.idle, self.calls)
        self.assertEqual(sum(r["checked"] for r in rows.values()), 2_592_000)
        self.assertEqual(len(small_groups(self.prompt)), 18)

    def test_different_build_in_trace(self):
        for row in self.calls:
            if row["server"] == "direct":
                row["library"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "traced and untraced"):
            reconcile(self.waves, self.idle, self.calls)

    def test_missing_receive(self):
        self.calls[0]["calls"]["recvfrom"][0] = self.calls[0]["checked"] - 1
        with self.assertRaises(ValueError):
            reconcile(self.waves, self.idle, self.calls)

    def test_sockets(self):
        self.prompt[0]["new_connections"] = "1"
        with self.assertRaises(ValueError):
            small_groups(self.prompt)
        self.idle[-1]["checked"] -= 1
        with self.assertRaises(ValueError):
            reconcile(self.waves, self.idle, self.calls)

    def test_incomplete_block(self):
        with self.assertRaises(ValueError):
            small_groups(self.prompt[:-1])
