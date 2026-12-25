"""An interrupted stream, a complete stream and a broken delimiter are distinct."""
from io import BytesIO
import unittest

from bench.live.stream import Events, Truncated
from bench.live.test_deadline import HEAD, END, chunk

ONE = b"data: 0\n\n"
TWO = ONE + b"data: 1\n\n"


class StreamTests(unittest.TestCase):
    def test_all_splits_and_reuse(self):
        for split in range(1, len(TWO)):
            with self.subTest(split=split):
                body = chunk(TWO[:split]) + chunk(TWO[split:]) + END
                reader = BytesIO(HEAD + body + b"HTTP/1.1 ")
                stream = Events(reader)
                stream.event()
                stream.event()
                stream.finish()
                self.assertEqual(reader.read(), b"HTTP/1.1 ")
                self.assertEqual(Events(BytesIO(HEAD + body)).drain(), 2)

    def test_only_prefixes_count_as_interrupted(self):
        for prefix in (b"", b"4", b"4\r", b"4\r\nda", chunk(ONE)):
            with self.subTest(prefix=prefix):
                Events(BytesIO(HEAD + prefix)).interrupted()
                with self.assertRaises(Truncated):
                    Events(BytesIO(HEAD + prefix)).drain()
        with self.assertRaises(AssertionError):
            Events(BytesIO(HEAD + chunk(ONE) + END)).interrupted()

    def test_bad_framing_cannot_pass_either_check(self):
        for suffix in (b"xx" + END, b"\r\n0\n\n", b"\r\n0\r\nbad\r\n\r\n", b"\r\ng\r\n", b"\r\n\r"):
            for check in (Events.drain, Events.interrupted):
                with self.subTest(suffix=suffix, check=check), self.assertRaises(AssertionError):
                    check(Events(BytesIO(HEAD + chunk(ONE)[:-2] + suffix)))
