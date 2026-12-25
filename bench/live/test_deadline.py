"""In-memory controls for the event-stream deadline observer."""
from io import BytesIO
import unittest
from unittest.mock import Mock, patch

from bench.live.deadline import observe


HEAD = (b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
        b"Transfer-Encoding: chunked\r\n\r\n")
END = b"0\r\n\r\n"


def chunk(data):
    return b"%x\r\n" % len(data) + data + b"\r\n"


class DeadlineTests(unittest.TestCase):
    def check(self, body, expected, count):
        result = {"period_ms": 100}
        actual = observe(Mock(), BytesIO(HEAD + body), 1, result)
        self.assertEqual(actual, expected, result)
        self.assertEqual(len(result["event_ms"]), count)

    def test_chunk_boundaries_do_not_end_events(self):
        data = b"data: 0\n\ndata: 1\n\n"
        for split in range(1, len(data)):
            with self.subTest(split=split):
                body = chunk(data[:split]) + chunk(data[split:])
                self.check(body + END, "terminal", 2)
                self.check(body, "eof_without_terminal", 2)
                self.check(body + b"2\r\na", "eof_mid_chunk", 2)
                self.check(body + b"g\r\n", "invalid_stream", 2)
        self.check(chunk(data) + END, "terminal", 2)
        self.check(b"".join(chunk(bytes([b])) for b in data) + END, "terminal", 2)

    def test_terminal_cannot_repair_bad_events(self):
        for data in (b"data: 1\n\n", b"date: 0\n\n", b"data: 0\n"):
            with self.subTest(data=data):
                self.check(chunk(data) + END, "invalid_stream", 0)

    def test_observation_limit_requires_recent_progress(self):
        for stamp, expected in ((0.499, "no_recent_event"), (0.5, "observation_limit")):
            with self.subTest(stamp=stamp):
                # Head, read start, completed event, next read check, final timestamp.
                with patch("bench.live.deadline.time.monotonic", side_effect=[0, 0, stamp, 1, 1]):
                    self.check(chunk(b"data: 0\n\n"), expected, 1)
