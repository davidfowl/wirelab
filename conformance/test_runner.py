"""Exercise the observer with complete, truncated and deliberately altered replies."""
import io
import json
import socket
import unittest

from run import CASES, equal, observe_request, quiet, reply, upload_bytes, wire


class ObserverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case["id"]: case for case in json.loads(CASES.read_text())["cases"]}

    def test_expect_observer(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            quiet(reader, 0)
            writer.sendall(b"a")
            with self.assertRaisesRegex(ValueError, "premature upload"):
                quiet(reader, 0)
            writer.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ValueError, "closed during"):
                quiet(reader, 0)

    def test_partial_uploads(self):
        payload = bytes(range(251)) * 300
        reader = io.BytesIO(payload)
        prefix = upload_bytes(reader, 65536)
        self.assertEqual(prefix, 65536)
        self.assertEqual(upload_bytes(reader, len(payload), prefix), len(payload))
        self.assertEqual(upload_bytes(io.BytesIO(payload[:-1]), len(payload)), len(payload) - 1)
        with self.assertRaisesRegex(ValueError, "65536"):
            upload_bytes(io.BytesIO(payload[:65536] + payload[:100]), len(payload))

    def test_post_observation(self):
        case = self.cases["client-api.sections"]
        head = b"POST /1 HTTP/1.1\r\nHost: 127.0.0.1:1234\r\nContent-Length: 5\r\n"
        raw = head + b"X-Test: one\r\nX-Test: two\r\n\r\na\x00\xff\r\n"
        observe_request(io.BytesIO(raw), 1234, 1, "POST", case["request"])
        for bad in (raw[:-1], raw.replace(b"one", b"two"), raw.replace(b"5", b"6"),
                    raw.replace(b"X-Test: one", b"Transfer-Encoding: chunked\r\nX-Test: one")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                observe_request(io.BytesIO(bad), 1234, 1, "POST", case["request"])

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
