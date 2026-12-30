"""Two threads may use one TLS peer of our tests, never both inside OpenSSL."""
from concurrent.futures import ThreadPoolExecutor
import socket
import ssl
import threading
import unittest

from .client_tls import Peer, TIMEOUT


class ObservedTurn:
    """Let the reader finish only when the writer has tried the peer's lock."""

    def __init__(self, lock):
        self.lock = lock
        self.writer_arrived = threading.Event()

    def __enter__(self):
        if not self.lock.acquire(blocking=False):
            self.writer_arrived.set()
            if not self.lock.acquire(timeout=TIMEOUT):
                raise TimeoutError("peer did not release the lock")

    def __exit__(self, *_):
        self.lock.release()


class Overlap:
    """Stand in for the TLS object and record the order of its calls."""

    def __init__(self):
        self.reading = threading.Event()
        self.calls = []

    def wrap_bio(self, incoming, outgoing, *, server_side):
        self.incoming = incoming
        return self

    def do_handshake(self):
        pass

    def read(self, size):
        if not self.reading.is_set():
            self.calls.append("read")
            self.reading.set()
            if not self.turn.writer_arrived.wait(TIMEOUT):
                raise TimeoutError("writer never reached the peer")
            self.calls.append("leave")
        # #492. Six bytes can arrive in one socket read or several.
        if self.incoming.pending < size:
            raise ssl.SSLWantReadError
        return self.incoming.read(size)

    def write(self, data):
        self.calls.append(data)
        # A writer bypassing the lock also wakes the reader. Its early
        # entry then fails the call order check without waiting for a timeout.
        self.turn.writer_arrived.set()


class Shared(unittest.TestCase):
    def test_a_write_waits_for_a_read(self):
        for together in (True, False):
            with self.subTest(together=together):
                self.exchange(together)

    def exchange(self, together):
        ours, theirs = socket.socketpair()
        with ours, theirs, ThreadPoolExecutor(max_workers=1) as pool:
            tls = Overlap()
            peer = Peer(ours, tls)
            peer.turn = tls.turn = ObservedTurn(peer.turn)
            theirs.sendall(b"xxxxxx" if together else b"x")
            reader = pool.submit(peer.recv, 6)
            self.assertTrue(tls.reading.wait(TIMEOUT))
            for _ in range(5):
                peer.sendall(b"reply")
                if not together:
                    theirs.sendall(b"x")
            self.assertEqual(reader.result(timeout=TIMEOUT), b"xxxxxx")
            self.assertEqual(tls.calls, ["read", "leave"] + [b"reply"] * 5)


if __name__ == "__main__":
    unittest.main()
