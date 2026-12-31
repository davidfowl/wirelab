"""Controls for the timed nginx upload observer. No network required."""
import asyncio
from unittest import IsolatedAsyncioTestCase

from .framing import observe


def upload(body, framing=b"Transfer-Encoding: chunked", connection=b"Connection: close"):
    reader = asyncio.StreamReader()
    reader.feed_data(b"POST /sum HTTP/1.1\r\nHost: wirelab.test\r\n" + connection
                     + b"\r\n" + framing + b"\r\n\r\n" + body)
    reader.feed_eof()
    return observe(reader, b"abc")


class OriginFraming(IsolatedAsyncioTestCase):
    async def test_allows_rechunking(self):
        self.assertEqual(await upload(b"abc", b"Content-Length: 3"), "fixed")
        self.assertEqual(await upload(b"1\r\na\r\n2\r\nbc\r\n0\r\n\r\n"), "chunked")
        self.assertEqual(await upload(b"3\r\nabc\r\n0\r\n\r\n", b"transfer-encoding: Chunked"), "chunked")

    async def test_excludes_both_rc6_exceptions(self):
        body = b"3\r\nabc\r\n0\r\n\r\n"
        with self.assertRaisesRegex(ValueError, "coding"):
            await upload(body, b"Transfer-Encoding: ,chunked")
        for line in (b"3", b"0"):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "size"):
                await upload(body.replace(line, line + b";novalue"))

    async def test_checks_payload_and_terminator(self):
        with self.assertRaisesRegex(ValueError, "changed"):
            await upload(b"abd", b"Content-Length: 3")
        for body in (b"3\r\nabd\r\n0\r\n\r\n", b"2\r\nab\r\n0\r\n\r\n",
                     b"3\r\nabc\r\n0\r\nX-End: yes\r\n\r\n"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                await upload(body)

    async def test_checks_timed_forwarding_policy(self):
        for field in (b"Connection: keep-alive", b"Connection: close\r\nExpect: 100-continue",
                      b"Connection: close\r\nX-WireLab-Offer: 1"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "policy"):
                await upload(b"abc", b"Content-Length: 3", field)
