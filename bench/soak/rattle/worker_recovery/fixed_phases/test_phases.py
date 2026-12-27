"""Check the live client gate and break the archived phase boundaries independently."""
import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from . import capture, replay


class Gate(IsolatedAsyncioTestCase):
    async def test_late_client_and_failed_checksum(self):
        traffic = capture.Separated(1, 0)
        traffic.ready = asyncio.Event()
        traffic.refused = capture.SLOTS
        log = []
        traffic.observe = log.append

        async def finish(agent, good):
            if not good:
                raise AssertionError("bad checksum")
            agent.served += 1

        async def client(agent, peer, index):
            log.append(index)

        with (patch.object(capture.Fixed, "finish", finish),
              patch.object(capture.Fixed, "client", client)):
            waiting = asyncio.create_task(traffic.client(None, 0))
            for _ in range(7):
                await traffic.finish(True)
            with self.assertRaisesRegex(AssertionError, "bad checksum"):
                await traffic.finish(False)
            await asyncio.sleep(0)
            self.assertFalse(waiting.done())
            self.assertEqual(log, [])
            await traffic.finish(True)
            await asyncio.wait_for(waiting, timeout=1)
            await asyncio.wait_for(traffic.client(None, 1), timeout=1)
            self.assertEqual(log, ["uploads", 0, 1])


class Evidence(TestCase):
    def setUp(self):
        root = replay.HERE / "split"
        _, self.rows, self.quiet = replay.prior.paired.load(root / "first" / "inherit")
        self.cuts = replay.prior.paired.records(root / "first-cuts.jsonl")
        self.bands = replay.prior.paired.records(root / "first-bands.jsonl")
        self.a, self.b = self.cuts[:2]

    def check(self):
        replay.period(self.rows[0], None, self.a, self.b, self.quiet[0])

    def test_boundary(self):
        self.check()
        self.a["served"] = 7
        with self.assertRaisesRegex(ValueError, "phase or volume"):
            self.check()

    def test_early_get_even_with_correct_total(self):
        for a, b in zip(self.a["tasks"], self.b["tasks"], strict=True):
            if b[0] - a[0] >= 33:
                a[0] += 33
                break
        with self.assertRaisesRegex(ValueError, "upload bytes"):
            self.check()

    def test_missing_get(self):
        index = next(i for i, (a, b) in enumerate(zip(self.a["tasks"], self.b["tasks"], strict=True))
                     if b[0] > a[0])
        self.b["tasks"][index][0] -= 1
        with self.assertRaisesRegex(ValueError, "GET bytes"):
            self.check()

    def test_balanced_shift_is_invisible(self):
        # Counters alone cannot verify each byte's identity. Move one
        # byte across phases in each direction, preserving every total.
        source = next(t for t in self.a["tasks"] if t[0] > 0)
        target = next(t for t, u in zip(self.a["tasks"], self.b["tasks"], strict=True)
                      if not t[0] and u[0])
        source[0] -= 1
        target[0] += 1
        self.check()

    def test_lost_task(self):
        self.b["tasks"].pop()
        with self.assertRaisesRegex(ValueError, "task roster"):
            self.check()

    def test_impossible_clocks(self):
        self.a["server_ns"] = self.b["server_ns"] + 1
        with self.assertRaisesRegex(ValueError, "non-nested clocks"):
            self.check()

    def test_runnable_beyond_window(self):
        self.a["queued_ns"] = self.a["wall_ns"]
        with self.assertRaisesRegex(ValueError, "queue clock"):
            self.check()

    def test_omitted_scan_cost(self):
        self.b["scan_ns"] = self.rows[0]["active_ns"]
        with self.assertRaisesRegex(ValueError, "scan outside"):
            self.check()

    def group(self):
        return replay.classify(self.rows[:3], self.quiet[:3], self.bands[:3], iter(self.cuts))

    def test_first_positive_read_is_after_uploads(self):
        self.assertEqual(self.group()[2], [[0, 42, 0], [0, 84, 0]])

    def test_extra_peak(self):
        ceiling = self.rows[0]["ceiling_kib"]
        self.a["rss_kib"] = ceiling + 1
        self.assertGreater(self.group()[1], ceiling)
