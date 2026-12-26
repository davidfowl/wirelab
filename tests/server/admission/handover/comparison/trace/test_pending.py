"""A client can reach the observation cutoff before or after a local write."""
import asyncio
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from .. import run
from .capture import normalize


class Pending(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, stage, trace, *, expired=True, delay=run.DELAY):
        now = 10.0
        budget = Mock()
        budget.expired.return_value = expired

        async def timeout(*args):
            nonlocal now
            now = 12.0
            raise TimeoutError

        async def sleep(seconds):
            nonlocal now
            now += seconds + .003

        def write(data):
            nonlocal now
            now += .001

        async def drain():
            nonlocal now
            now += .002

        reader = SimpleNamespace(readexactly=timeout)
        writer = Mock(write=Mock(side_effect=write), drain=AsyncMock(side_effect=drain))
        writer.get_extra_info.return_value = ("127.0.0.1", 12345)
        connect = timeout if stage == "connect" else AsyncMock(return_value=(reader, writer))
        clock = SimpleNamespace(time=lambda: now, monotonic_ns=lambda: round(now * 1e9))
        api = SimpleNamespace(get_running_loop=lambda: clock, open_connection=connect, sleep=sleep,
                              timeout=lambda _: nullcontext(budget), IncompleteReadError=asyncio.IncompleteReadError)
        counts, held = Counter(), []
        times = {name: [] for name in ("fresh", "reuse", "dispatch", "wire")}
        with patch.object(run, "asyncio", api), patch.object(run, "time", clock):
            outcome = await run.client(0, None, 10, 11, counts, times, held, trace=trace, delay=delay)

        self.assertEqual(outcome, (0, None))
        self.assertEqual(counts, dict(fresh=1, fresh_pending=1))
        self.assertEqual(times["wire"], [])
        if stage == "connect":
            self.assertEqual(held, [])
            self.assertEqual(times["dispatch"], [])
        else:
            self.assertEqual(held, [writer])
            self.assertEqual(len(times["dispatch"]), 1)
            writer.write.assert_called_once_with(run.GET)
            writer.drain.assert_awaited_once()
            if trace is None:
                writer.get_extra_info.assert_not_called()
            else:
                writer.get_extra_info.assert_called_once_with("sockname")

    async def test_pending_connect_has_no_socket(self):
        attempts = []
        await self.exercise("connect", attempts)
        self.assertEqual(attempts, [dict(phase="fresh", result="pending",
                                         begin=10_000_000_000, end=12_000_000_000)])
        normalize(dict(start=10_000_000_000, attempts=[attempts]), [])
        self.assertIsNone(attempts[0]["peer"])

    async def test_pending_reply_has_local_drain_only(self):
        attempts = []
        await self.exercise("reply", attempts)
        normalize(dict(start=10_000_000_000, attempts=[attempts]), [])
        send = round(run.DELAY * 1e9)
        self.assertEqual(attempts, [dict(phase="fresh", result="pending", begin=0, peer=1,
                                         due=send, write=send + 3_000_000,
                                         queued=send + 4_000_000, drained=send + 6_000_000,
                                         end=2_000_000_000)])

    async def test_same_counts_without_trace(self):
        for stage in ("connect", "reply"):
            with self.subTest(stage=stage):
                await self.exercise(stage, None)

    async def test_other_timeouts_are_not_cutoffs(self):
        with self.assertRaises(TimeoutError):
            await self.exercise("reply", [], expired=False)

    async def test_direct_write_does_not_sleep(self):
        attempts = []
        await self.exercise("reply", attempts, delay=0)
        self.assertEqual(attempts[0]["due"], attempts[0]["write"])
