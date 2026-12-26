"""Count submissions on both sockets. A successful final alone can hide a replay."""
from contextlib import contextmanager
from pathlib import Path
import select
import socket
import struct
import tempfile
import unittest

from .run import CLIENT, altered, check_reply, finish, offer, process

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx"
CLOSING = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 1\r\n\r\nx"


class Session(unittest.TestCase):
    def request(self, sock, path):
        data = bytearray()
        while not data.endswith(b"\r\n\r\n"):
            part = sock.recv(1024)
            self.assertTrue(part and len(data) < 8192)
            data.extend(part)
        self.assertEqual(data.split(b"\r\n")[0], b"GET " + path + b" HTTP/1.1")
        self.assertEqual(data.count(b"GET "), 1)

    @contextmanager
    def pair(self, first=OK, dll=CLIENT):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(6)
            with process(dll, listener.getsockname()[1]) as app:
                offer(app, b"/first")
                with listener.accept()[0] as old:
                    old.settimeout(6)
                    self.request(old, b"/first")
                    old.sendall(first)
                    check_reply(app, 1, 0, b"x")
                    yield listener, app, old
                    self.assertFalse(select.select([listener], [], [], 0)[0], "unexpected reconnect")

    def test_fresh_only_for_an_unsent_get(self):
        for first in (OK, CLOSING):
            with self.subTest(first=first), self.pair(first) as (listener, app, old):
                if first == OK:
                    old.shutdown(socket.SHUT_WR)
                # An explicit close already forbids reuse, even without FIN.
                offer(app, b"/next")
                with listener.accept()[0] as new:
                    new.settimeout(6)
                    self.assertEqual(old.recv(1), b"")
                    self.request(new, b"/next")
                    new.sendall(OK)
                    check_reply(app, 2, int(first == OK), b"x")
                    offer(app, b"/third")
                    self.request(new, b"/third")
                    new.sendall(OK)
                    check_reply(app, 2, int(first == OK), b"x")
                    self.assertEqual(finish(app), b"")
                    self.assertEqual(new.recv(1), b"")

    def test_ambiguous_terminal_state_does_not_reconnect(self):
        with self.pair(CLOSING.replace(b": close", b": more, close")) as (_, app, old):
            offer(app, b"/next")
            self.assertEqual(finish(app, 1), b"IOException")
            self.assertEqual(old.recv(1), b"")

    def test_no_speculative_reconnect(self):
        with self.pair() as (_, app, old):
            old.shutdown(socket.SHUT_WR)
            self.assertEqual(finish(app), b"")
            self.assertEqual(old.recv(1), b"")

    def test_idle_data_or_reset_is_terminal(self):
        for reset in (False, True):
            with self.subTest(reset=reset), self.pair() as (_, app, old):
                if reset:
                    old.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    old.close()
                else:
                    old.sendall(OK)
                offer(app, b"/next")
                self.assertIn(finish(app, 1), [b"SocketException", b"IOException", b"InvalidDataException"])
                if not reset:
                    try:
                        self.assertEqual(old.recv(1), b"")
                    except ConnectionResetError:
                        pass  # Closing with unread bytes can reset the connection.

    def test_no_second_attempt_after_handler_received_get(self):
        for prefix in (b"", OK[:8], OK[:-1]):
            with self.subTest(prefix=prefix), self.pair() as (_, app, old):
                offer(app, b"/next")
                self.request(old, b"/next")
                old.sendall(prefix)
                old.shutdown(socket.SHUT_WR)
                self.assertIn(finish(app, 1), [b"EndOfStreamException", b"IOException", b"InvalidDataException"])
                self.assertEqual(old.recv(1), b"")

    def test_reply_count_misses_duplicate_in_altered_build(self):
        with tempfile.TemporaryDirectory() as work:
            replay = altered(Path(work), replay=True)
            with self.pair(dll=replay) as (listener, app, old):
                offer(app, b"/next")
                self.request(old, b"/next")
                old.shutdown(socket.SHUT_WR)
                with listener.accept()[0] as fresh:
                    fresh.settimeout(6)
                    self.request(fresh, b"/next")
                    fresh.sendall(OK)
                    check_reply(app, 2, 0, b"x")
                    self.assertEqual(finish(app), b"")
