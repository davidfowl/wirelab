import io
import platform
import socket
import sys
import unittest

from tests.server.admission.receive_stamps import stamps


class Bounds(unittest.TestCase):
    def test_intersection(self):
        # Offsets [98, 102] and [100, 105] yield [100, 102].
        before, after = (10, 112, 14), [30, 135, 35]
        self.assertEqual(stamps.bounds(before, after, 121, 15, 25), (19, 21))
        self.assertEqual(stamps.bounds(before, after, 121, 20, 20), (20, 20))
        self.assertEqual(stamps.bounds(before, (30, 135, 33), 121, 15, 25), (19, 19))

    def test_inconsistent(self):
        samples = [(10, 112, 14), (30, 135, 35), 121, 15, 25]
        for index, value in [(0, None), (0, (10, 11)), (0, (14, 112, 10)),
                             (1, (13, 115, 15)), (1, (30, 138, 35)), (2, None),
                             (2, True), (2, 121.0), (2, 114), (2, 128), (3, 26), (4, -1)]:
            args = samples.copy()
            args[index] = value
            with self.subTest(args=args), self.assertRaises(ValueError):
                stamps.bounds(*args)

    def test_control_message(self):
        def stamp(seconds, ns):
            return socket.SOL_SOCKET, 64, stamps.TIMESPEC.pack(seconds, ns)
        ok = stamp(12, 9)
        self.assertEqual(stamps._timestamp([ok], 0), 12_000_000_009)
        for messages, flags in [([], 0), ([ok, ok], 0), ([ok], socket.MSG_CTRUNC),
                                ([stamp(1, 10**9)], 0), ([stamp(1, -1)], 0),
                                ([(socket.SOL_SOCKET, 64, b"")], 0)]:
            with self.assertRaises(ValueError):
                stamps._timestamp(messages, flags)


@unittest.skipUnless(sys.platform == "linux" and platform.machine() == "x86_64", "Linux x86-64")
class Loopback(unittest.TestCase):
    def test_buffered(self):
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(3)
            with socket.create_connection(listener.getsockname(), 3) as client, listener.accept()[0] as peer:
                peer.settimeout(3)
                raw = stamps.StampedReader(client)
                with io.BufferedReader(raw) as reader:
                    self.assertIsNone(raw.last)
                    self.assertEqual(raw.readinto(bytearray()), 0)
                    for payload in (b"first\n", b"second\n"):
                        before = stamps.clock()
                        peer.sendall(payload)
                        self.assertEqual(reader.readline(), payload)
                        after = stamps.clock()
                        self.assertIs(type(raw.last), int)
                        self.assertLessEqual(before[1], raw.last)
                        self.assertLessEqual(raw.last, after[1])
                    last = raw.last
                    peer.shutdown(socket.SHUT_WR)
                    self.assertEqual(reader.read(), b"")
                    self.assertEqual(raw.last, last)
                self.assertEqual(client.gettimeout(), 3)
                client.sendall(b"!")
                self.assertEqual(peer.recv(1), b"!")
                with self.assertRaises(ValueError):
                    raw.readinto(bytearray(1))
