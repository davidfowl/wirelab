"""The client and the upstream attempt must agree on the final outcome."""
import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock

from bench.soak import run
from . import admission


class Attempts(TestCase):
    def test_one_origin_attempt_for_each_offer(self):
        busy = "2 1 POST /sum 127.0.0.1:8000 503 503\n"
        fresh = "3 1 POST /sum 127.0.0.1:8000 200 200\n"

        def check(log):
            admission.check_attempts(admission.observations(log, 8000))

        check(busy + fresh)
        for altered in (busy, busy + fresh + fresh, fresh + busy,
                        busy.replace("127.0.0.1:8000 503", "- -") + fresh,
                        busy.replace("503 503", "503 200") + fresh,
                        busy + fresh.replace("8000", "8001"),
                        busy + fresh.replace("3 1", "2 1"),
                        busy + fresh.rstrip()):
            with self.subTest(log=altered), self.assertRaises(ValueError):
                check(altered)


class Downstream(IsolatedAsyncioTestCase):
    async def exchange(self, response, expected):
        peer = run.Peer(None)
        peer.writer = Mock(drain=AsyncMock())
        peer.reader = asyncio.StreamReader()
        peer.reader.feed_data(response)
        peer.reader.feed_eof()
        statuses = []
        await admission.begin(peer, b"Content-Length: 8", statuses)
        await admission.finish(peer, admission.UPLOAD, expected, statuses)
        return statuses

    async def test_grant_can_precede_refusal(self):
        grant = b"HTTP/1.1 100 Continue\r\n\r\n"
        refusal = b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n"
        self.assertEqual(await self.exchange(grant + refusal, 503), [100, 503])
        with self.assertRaises(ValueError):
            await self.exchange(grant + refusal, 200)
        with self.assertRaises(ValueError):
            await self.exchange(refusal, 503)
        with self.assertRaises(EOFError):
            await self.exchange(grant, 503)

    async def test_only_a_complete_checked_body_counts(self):
        wanted = b"8 %d" % run.checksum(b"original")
        heads = (b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\n"
                 b"Content-Length: %d\r\n\r\n" % len(wanted))
        self.assertEqual(await self.exchange(heads + wanted, 200), [100, 200])
        for body in (b"", wanted[:-1], wanted + b"x", wanted[:-1] + b"x"):
            with self.subTest(body=body), self.assertRaises((EOFError, ValueError)):
                await self.exchange(heads + body, 200)
