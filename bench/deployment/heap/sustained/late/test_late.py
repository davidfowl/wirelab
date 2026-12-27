"""Keep invalid traces and overlapping runs separate from the paired result."""
import unittest

from ..receive import calls, report as receive
from .report import HERE, checked, read, sustained


class Late(unittest.TestCase):
    def test_matched(self):
        counts, waves, quiet, prompt = read(HERE)
        self.assertEqual(sum(r["checked"] for r in waves.values()), 2_592_000)
        self.assertEqual(sum(int(r["requests"]) for r in prompt.values()), 360_000)
        self.assertEqual(sum(r["checked"] for r in quiet.values()), 18_000)
        self.assertEqual([r["calls"]["recvfrom"][0] for r in counts], [1280, 640, 640, 1280])

    def test_short_trace(self):
        rows = receive.records(HERE / "incomplete.jsonl")
        self.assertEqual(rows[1]["calls"]["sendto"], [639, 0])
        with self.assertRaisesRegex(ValueError, "missing calls"):
            calls.check(list(checked(rows, "calls", {})))

    def test_overlap_kept_separately(self):
        ids = {}
        waves = checked(receive.records(HERE / "trials.jsonl"), "trials", ids)
        overlap = checked(receive.records(HERE / "overlap.jsonl"), "idle", ids)
        _, first = sustained.read(waves, overlap)
        self.assertEqual(len(first), 9)

    def test_different_application(self):
        samples = receive.records(HERE / "prompt.jsonl")
        samples[0]["app"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "build changed"):
            list(checked(samples, "prompt", {}))
