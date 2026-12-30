"""Two threads may use one TLS peer of our tests, never both inside OpenSSL."""
import socket
import ssl
import threading
import time
import unittest

from .client_tls import Peer


class Overlap:
    """Stands in for Python's TLS object, which fails now and then when it is shared."""

    def __init__(self):
        self.inside, self.shared, self.reads = 0, False, 0

    def visit(self):
        self.inside += 1
        self.shared |= self.inside > 1
        time.sleep(.02)
        self.shared |= self.inside > 1
        self.inside -= 1

    def do_handshake(self):
        pass

    def read(self, size):
        self.reads += 1
        self.visit()
        if self.reads < 5:
            raise ssl.SSLWantReadError
        return b"done"

    def write(self, data):
        self.visit()


class Context:
    def __init__(self, tls):
        self.tls = tls

    def wrap_bio(self, *_, server_side):
        return self.tls


class Shared(unittest.TestCase):
    def test_a_write_waits_for_a_read(self):
        ours, theirs = socket.socketpair()
        with ours, theirs:
            tls = Overlap()
            peer = Peer(ours, Context(tls))
            theirs.sendall(b"x")
            reader = threading.Thread(target=lambda: self.assertEqual(peer.recv(1), b"done"))
            reader.start()
            for _ in range(5):
                peer.sendall(b"reply")
                theirs.sendall(b"x")
            reader.join(5)
            self.assertFalse(reader.is_alive())
            self.assertFalse(tls.shared)


if __name__ == "__main__":
    unittest.main()
