"""Script replies and inspect each write without opening a socket."""
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch

from . import buffered

OK = b"HTTP/1.1 200 OK\r\nContent-Length: "
HEAD = OK + b"12\r\n\r\n"
GET = HEAD + b"Hello World!"
DATA = b"a\x00\xff\r\n"
ECHO = OK + b"5\r\n\r\n" + DATA
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
CLOSE = b"Connection: close\r\n\r\n"
LAST = OK + b"12\r\n" + CLOSE + b"Hello World!"
MISSING = b"HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\n" + CLOSE + b"Not found"
HOST = b" HTTP/1.1\r\nHost: example.org\r\n"
POST = b"POST /echo" + HOST + b"Content-Length: 5\r\n"


class Buffered(TestCase):
    def observe(self, profile, replies):
        self.steps, self.writes = [], []
        reader = BytesIO(replies)
        with patch.object(buffered.socket, "create_connection") as connect:
            peer = connect.return_value.__enter__.return_value
            peer.makefile.return_value = reader
            peer.sendall.side_effect = lambda data: self.writes.append((reader.tell(), data))
            buffered.exchange(8080, profile, self.steps)
            connect.assert_called_once()
        self.assertEqual(self.steps, buffered.EXPECTED[profile])

    def test_buffered(self):
        self.observe("buffered", GET + HEAD + ECHO + GET + MISSING)
        self.assertEqual(self.writes, [
            (0, b"GET /" + HOST + b"\r\n"),
            (len(GET), b"HEAD /" + HOST + b"\r\n"),
            (len(GET + HEAD), POST + b"\r\n" + DATA),
            (len(GET + HEAD + ECHO), b"GET /" + HOST + b"\r\n"),
            (len(GET + HEAD + ECHO + GET), b"GET /missing" + HOST + CLOSE),
        ])

    def test_continue(self):
        self.observe("continue", GRANT + ECHO + LAST)
        self.assertEqual(self.writes, [
            (0, POST + b"Expect: 100-continue\r\n\r\n"),
            (len(GRANT), DATA),
            (len(GRANT + ECHO), b"GET /" + HOST + CLOSE),
        ])

    def test_no_body_before_grant(self):
        with self.assertRaises(AssertionError):
            self.observe("continue", ECHO + LAST)
        self.assertEqual(self.writes, [(0, POST + b"Expect: 100-continue\r\n\r\n")])
        self.assertEqual(self.steps, [])

    def test_first_mismatch_stops_the_record(self):
        for replies, count in [
            (LAST, 0),
            (GET + HEAD.replace(b"12", b"0"), 1),
            (GET + GET + ECHO + GET + MISSING, 2),
            (GET + HEAD + ECHO[:-1] + b"!", 2),
            (GET + HEAD + ECHO + GET + MISSING.replace(b"404", b"200"), 4),
            (GET + HEAD + ECHO + GET + MISSING + b"!", 5),
        ]:
            with self.subTest(count=count):
                with self.assertRaises(AssertionError):
                    self.observe("buffered", replies)
                self.assertEqual(self.steps, buffered.EXPECTED["buffered"][:count])
