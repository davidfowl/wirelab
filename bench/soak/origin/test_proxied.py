"""Check both HTTP legs of a proxied offer with in-memory replies."""
import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from bench.soak import run
from . import proxied

CONTINUE = b"HTTP/1.1 100 Continue\r\n\r\n"
OK = b"X-WireLab-Upstream: 200\r\n"
BUSY = b"X-WireLab-Upstream: 503\r\n"
DATA = b"abc"
TOTAL = run.checksum(DATA)
RESULT = b"3 %d" % TOTAL
INVALID = (AssertionError, ValueError)


def reply(status, body, fields):
    line = b"200 OK" if status == 200 else b"503 Service Unavailable"
    return b"HTTP/1.1 %s\r\nContent-Length: %d\r\n%s\r\n%s" % (line, len(body), fields, body)


class Proxied(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(asyncio, "open_connection", side_effect=RuntimeError("unexpected dial")))

    def peer(self, responses):
        peer = proxied.Peer(None)
        peer.writer = Mock(drain=AsyncMock())
        peer.reader = asyncio.StreamReader()
        peer.reader.feed_data(responses)
        peer.reader.feed_eof()
        return peer

    async def test_checked_upload_then_get_on_one_connection(self):
        for chunked in (False, True):
            with self.subTest(chunked=chunked):
                peer = self.peer(CONTINUE + reply(200, RESULT, OK) + reply(200, b"?next", OK))
                writer = peer.writer
                peer.ordinal = 3
                await peer.upload(DATA, TOTAL, chunked)
                self.assertIs(peer.writer, writer)
                peer.ordinal = 4
                await peer.get(b"/echo?next", b"?next")
                sent = b"".join(call.args[0] for call in writer.write.call_args_list)
                head, rest = sent.split(b"\r\n\r\n", 1)
                headers = head.lower().split(b"\r\n")
                self.assertIn(b"expect: 100-continue", headers)
                self.assertEqual(headers.count(b"x-wirelab-offer: 3"), 1)
                framing = b"transfer-encoding: chunked" if chunked else b"content-length: 3"
                self.assertIn(framing, headers)
                body = b"3\r\nabc\r\n0\r\n\r\n" if chunked else DATA
                self.assertTrue(rest.startswith(body + b"GET /echo?next HTTP/1.1\r\n"))
                self.assertIn(b"x-wirelab-offer: 4", rest.lower().split(b"\r\n"))
                self.assertEqual(sent.lower().count(b"x-wirelab-offer:"), 2)

    async def test_only_an_empty_origin_refusal_after_continue_counts(self):
        refused = reply(503, b"", BUSY)
        for ordinal, chunked in ((None, False), (3, False), (3, True)):
            peer = self.peer(CONTINUE + refused)
            self.assertIsNone(peer.ordinal)
            peer.ordinal = ordinal
            with self.subTest(ordinal=ordinal, chunked=chunked), self.assertRaises(run.Refused):
                await peer.upload(DATA, TOTAL, chunked)
        for response in (refused, reply(503, b"busy\n", b""),
                         CONTINUE + reply(503, b"busy\n", b""), CONTINUE + reply(503, b"busy\n", BUSY),
                         *(CONTINUE + reply(503, b"", field) for field in (b"", BUSY + BUSY, OK))):
            peer = self.peer(response)
            peer.ordinal = 3
            with self.subTest(response=response), self.assertRaises(INVALID):
                await peer.upload(DATA, TOTAL, False)

    async def test_success_requires_matching_body_and_one_upstream_200(self):
        for upload, wanted in ((False, b"?next"), (True, RESULT)):
            for fields, body in ((b"", wanted), (OK + OK, wanted), (BUSY, wanted), (OK, b"x" + wanted[1:])):
                response = reply(200, body, fields)
                peer = self.peer(CONTINUE + response if upload else response)
                peer.ordinal = 3
                with self.subTest(response=response, upload=upload), self.assertRaises(INVALID):
                    if upload:
                        await peer.upload(DATA, TOTAL, True)
                    else:
                        await peer.get(b"/echo?next", wanted)

    async def test_next_offer_after_refusal_uses_a_fresh_connection_without_replay(self):
        # The proxy can close when it finishes a reply with upload bytes outstanding.
        for chunked in (False, True):
            old = self.peer(CONTINUE + reply(503, b"", BUSY))
            new = self.peer(reply(200, b"?next", OK))
            peer = proxied.Peer(None)
            with self.subTest(chunked=chunked), patch.object(asyncio, "open_connection", side_effect=[
                    (old.reader, old.writer), (new.reader, new.writer)]) as dial:
                peer.ordinal = 74
                with self.assertRaises(run.Refused):
                    await peer.upload(DATA, TOTAL, chunked)
                peer.ordinal = 114
                await peer.get(b"/echo?next", b"?next")
                self.assertEqual(dial.await_count, 2)
                old.writer.close.assert_called_once()
                old_bytes = b"".join(call.args[0] for call in old.writer.write.call_args_list)
                self.assertEqual(old_bytes.count(b"POST /sum "), 1)
                self.assertIn(b"X-WireLab-Offer: 74\r\n", old_bytes)
                self.assertNotIn(b"GET ", old_bytes)
                new.writer.write.assert_called_once_with(
                    b"GET /echo?next HTTP/1.1\r\nHost: wirelab.test\r\nX-WireLab-Offer: 114\r\n\r\n")
                peer.close()
