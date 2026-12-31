"""Does the check for Blood's silent close (#436) accept that state and no other?"""
import socket
import unittest
from unittest import mock

from tests.library import duplex


class SilentClose(unittest.TestCase):
    def setUp(self):
        with socket.create_server((duplex.HOST, 0)) as listener:
            self.port = listener.getsockname()[1]
            self.client = socket.create_connection((duplex.HOST, self.port), 5)
            self.server, _ = listener.accept()
        self.addCleanup(self.client.close)
        self.addCleanup(self.server.close)
        self.server.setblocking(False)

    def fill(self):
        """Send until the client's end and ours are full."""
        try:
            while True:
                self.server.send(bytes(1 << 16))
        except BlockingIOError:
            pass

    def test_a_server_that_did_not_close(self):
        self.fill()
        self.assertFalse(duplex.silent_close(self.port, self.client))

    def test_a_close_with_part_of_the_reply_unsent(self):
        self.fill()
        self.server.close()
        self.assertTrue(duplex.silent_close(self.port, self.client))

    def test_a_close_that_the_client_sees(self):
        self.server.close()
        self.assertFalse(duplex.silent_close(self.port, self.client))

    def test_only_blood_may_do_it(self):
        """The upload times out. The state in the kernel decides, and then the library."""
        with mock.patch.object(duplex, "kernel", return_value=("04", 2, 0)), \
                mock.patch.object(duplex.socket.socket, "sendall", side_effect=socket.timeout), \
                socket.create_server((duplex.HOST, 0)) as listener:
            port = listener.getsockname()[1]
            duplex.blocked(port, "blood")
            for library in ("csharp", "rattle", "rust"):
                with self.assertRaisesRegex(ValueError, "still open"):
                    duplex.blocked(port, library)
            with mock.patch.object(duplex, "kernel", return_value=("01", 2, 0)), self.assertRaisesRegex(ValueError, "still open"):
                duplex.blocked(port, "blood")


if __name__ == "__main__":
    unittest.main()
