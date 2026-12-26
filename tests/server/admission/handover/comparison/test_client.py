"""Separate a closed idle peer from a GET that received no complete reply."""
import asyncio
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from . import run

HEAD = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n"
OK = HEAD + b"\r\nHello World!"
CLOSE = HEAD + b"Connection: x, Close\r\n\r\nHello World!"


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_reply_requires_the_complete_body(self):
        for data, outcome in [(b"", "empty"), (b"H", "partial"), (OK[:-1], "partial"),
                              (OK, "reply"), (CLOSE, "announced")]:
            with self.subTest(data=data):
                reader = asyncio.StreamReader()
                reader.feed_data(data)
                reader.feed_eof()
                self.assertEqual(await run.receive(reader), outcome)

    async def play(self, *replies):
        # Each (response, eof) is delivered only after the corresponding
        # GET. An EOF after a complete response can be noticed before reuse.
        now = 0
        script = iter(replies)

        async def sleep(seconds):
            nonlocal now
            now += seconds

        async def connect(host, port):
            reader = asyncio.StreamReader()

            def write(data):
                self.assertEqual(data, run.GET)
                response, eof = next(script)
                reader.feed_data(response)
                if eof:
                    reader.feed_eof()

            return reader, SimpleNamespace(write=write, drain=AsyncMock(), close=Mock())

        clock = SimpleNamespace(time=lambda: now)
        budget = Mock()
        api = SimpleNamespace(get_running_loop=lambda: clock, sleep=sleep, open_connection=connect,
                              timeout=lambda _: nullcontext(budget), IncompleteReadError=asyncio.IncompleteReadError)
        counts = Counter()
        times = {key: [] for key in ("fresh", "reuse", "wire", "dispatch")}
        # Give the final send time to start, then let it finish in grace.
        stop = (len(replies) - 1) * (2 * run.DELAY + run.PAUSE) + run.DELAY
        with patch.object(run, "asyncio", api):
            done, first = await run.client(0, SimpleNamespace(random=lambda: 1), 0, stop, counts, times, [])
        self.assertEqual(list(script), [])
        budget.reschedule.assert_called_with(None)
        self.assertEqual(len(times["wire"]), done)
        self.assertEqual(first is not None, done > 0)
        return done, counts

    async def test_missing_first_and_reused_replies(self):
        for data, outcome in [(b"", "empty"), (OK[:-1], "partial")]:
            with self.subTest(outcome=outcome):
                self.assertEqual(await self.play((data, True)),
                                 (0, {"fresh": 1, "fresh_" + outcome: 1}))
                self.assertEqual(await self.play((OK, False), (data, True)),
                                 (1, {"fresh": 1, "fresh_reply": 1, "reuse": 1, "reuse_" + outcome: 1}))

    async def test_replacement_is_fresh(self):
        self.assertEqual(await self.play((OK, False), (OK, False)),
                         (2, dict(fresh=1, fresh_reply=1, reuse=1, reuse_reply=1)))
        self.assertEqual(await self.play((CLOSE, False), (OK, False)),
                         (2, dict(fresh=2, fresh_announced=1, fresh_reply=1)))
        self.assertEqual(await self.play((OK, True), (OK, False)),
                         (2, dict(fresh=2, fresh_reply=2, noticed=1)))
