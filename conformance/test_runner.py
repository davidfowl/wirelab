"""Exercise the observer with complete, truncated and deliberately altered replies."""
import io
import json
import unittest

from run import CASES, equal, reply, wire


class ObserverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case["id"]: case for case in json.loads(CASES.read_text())["cases"]}

    def test_admission(self):
        grant, deny = [s["expect"] for s in self.cases["admission.overlap"]["steps"][:2]]
        interim = b"HTTP/1.1 100 Continue\r\n"
        final = b"HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n"
        close = b"Connection: Close\r\n\r\n"
        reply(io.BytesIO(interim + b"\r\n"), grant)
        reply(io.BytesIO(final + close), deny)
        for image, expected in ((interim + b"Content-Length: 0\r\n\r\n", grant),
                                (interim + b"\r\n" + final + close, deny),
                                (final + b"\r\n", deny)):
            with self.subTest(image=image), self.assertRaises(ValueError):
                reply(io.BytesIO(image), expected)

    def test_requires_framing(self):
        expected = self.cases["stream.fixed"]["expect"][0]
        for fields in (b"", b"Content-Length: 4\r\n", b"Content-Length: 3\r\n" * 2,
                       b"Transfer-Encoding: chunked\r\nContent-Length: 3\r\n"):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                reply(io.BytesIO(b"HTTP/1.1 200 OK\r\n" + fields + b"\r\na\r\n"), expected)

    def test_abort_has_no_success_marker(self):
        expected = self.cases["stream.abort"]["expect"][0]
        partial = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"
        for extra in (b"0\r\n\r\n", b"HTTP/1.1 500 Error\r\n\r\n"):
            reader = io.BytesIO(partial + extra)
            reply(reader, expected)
            with self.assertRaises(ValueError):
                equal(reader.read(1), b"", "EOF")

    def test_wrong_block_same_length(self):
        expected = {"status": 200, "length": 16384}
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 16384\r\n\r\n"
        data = b"A" * 8192 + b"B" * 8192
        reply(io.BytesIO(head + data), expected, data)
        with self.assertRaisesRegex(ValueError, "offset 8192"):
            reply(io.BytesIO(head + b"A" * 16384), expected, data)

    def test_split_oracle(self):
        case = self.cases["server.chunk-trailer-reuse"]
        self.assertEqual(wire(case["body"]), b"3\r\na\r\n\r\n0\r\nX-Note:end\r\n\r\n")
        first, second = case["expect"]
        echo = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nX-Observed-Note: yes\r\n\r\na\r\n"
        tail = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\nHello World!"
        for image in (echo[:-1] + tail, echo + b"x" + tail, echo + tail[:-1],
                      echo.replace(b"yes", b"no") + tail):
            with self.assertRaises(ValueError):
                reader = io.BytesIO(image)
                reply(reader, first)
                reply(reader, second)
        reader = io.BytesIO(echo + tail)
        reply(reader, first)
        reply(reader, second)
        self.assertEqual(reader.read(), b"")


if __name__ == "__main__":
    unittest.main()
