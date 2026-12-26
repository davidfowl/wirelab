"""Malformed TX metadata and real whole and split GETs on Linux loopback."""
import errno
import platform
import select
import socket
import sys
import time
import unittest
from unittest.mock import Mock

from tests.library.idle_slots import GET
from . import tx


@unittest.skipUnless(sys.platform == "linux" and platform.machine() == "x86_64", "Linux x86-64")
class Transmit(unittest.TestCase):
    def setUp(self):
        self.software = (12, 123, 0, 0, 0, 0)
        self.info = (errno.ENOMSG, 4, 0, 0, 0, 0, 36, bytes(16))
        self.stamp = (*tx.STAMP_KEY, tx.STAMP.pack(*self.software))
        self.error = (*tx.ERROR_KEY, tx.ERROR.pack(*self.info))

    def test_envelope(self):
        messages = [self.error, self.stamp]
        flags = socket.MSG_ERRQUEUE
        self.assertEqual(tx._record(b"", messages, flags, None), [36, 12_000_000_123])
        for bad in ([], [self.stamp], [self.error], [self.stamp]*2, [self.error]*2,
                    messages + [self.error], messages + [(1, 64, bytes(16))],
                    [self.error, (1, 65, bytes(47))], [self.stamp, (0, 11, bytes(16))]):
            with self.subTest(messages=bad), self.assertRaises(ValueError):
                tx._record(b"", bad, flags, None)
        for payload, bits, address in ((b"x", flags, None), (b"", flags, ("127.0.0.1", 1)),
                                       (b"", 0, None), (b"", flags | socket.MSG_TRUNC, None),
                                       (b"", flags | socket.MSG_CTRUNC, None)):
            with self.assertRaises(ValueError):
                tx._record(payload, messages, bits, address)

    def test_timestamp_and_origin(self):
        for values in ((0,)*6, (-1, 0, 0, 0, 0, 0), (2, -1, 0, 0, 0, 0),
                       (2, 10**9, 0, 0, 0, 0), (2, 0, 0, 0, 1, 2)):
            stamp = (*tx.STAMP_KEY, tx.STAMP.pack(*values))
            with self.assertRaises(ValueError):
                tx._record(b"", [stamp, self.error], socket.MSG_ERRQUEUE, None)
        for i, value in [(0, errno.EIO), (1, 2), (2, 1), (3, 1), (4, 1),
                         (5, 1), (5, 2), (7, b"x"*16)]:
            fields = list(self.info)
            fields[i] = value
            error = (*tx.ERROR_KEY, tx.ERROR.pack(*fields))
            with self.subTest(index=i), self.assertRaises(ValueError):
                tx._record(b"", [self.stamp, error], socket.MSG_ERRQUEUE, None)

    def test_restore_on_error_and_empty(self):
        peer = Mock(spec=socket.socket)
        peer.gettimeout.return_value = 15
        peer.recvmsg.return_value = (b"", [], socket.MSG_ERRQUEUE, None)
        with self.assertRaises(ValueError):
            tx.drain(peer)
        peer.setblocking.assert_called_once_with(False)
        peer.settimeout.assert_called_once_with(15)
        peer.recvmsg.side_effect = BlockingIOError(errno.EAGAIN, "empty")
        self.assertEqual(tx.drain(peer), [])
        self.assertEqual(peer.settimeout.call_count, 2)

    def test_whole_and_split(self):
        # The nonfinal split sends end in the G of the next request.
        for writes in ([GET]*3, [GET + b"G", GET[1:] + b"G", GET[1:]]):
            with self.subTest(writes=writes), socket.create_server(("127.0.0.1", 0)) as listener:
                listener.settimeout(3)
                with socket.create_connection(listener.getsockname(), 3) as client, listener.accept()[0] as peer:
                    peer.settimeout(3)
                    tx.enable(client)
                    poll = select.poll()
                    poll.register(client, select.POLLERR)
                    total = 0
                    for data in writes:
                        before = time.time_ns()
                        client.sendall(data)
                        total += len(data)
                        self.assertTrue(poll.poll(3000))
                        (offset, stamp), = tx.drain(client)
                        self.assertEqual(offset, total - 1)
                        self.assertLessEqual(before, stamp)
                        self.assertLessEqual(stamp, time.time_ns())
                        self.assertEqual(client.gettimeout(), 3)
                        self.assertEqual(tx.drain(client), [])
                        self.assertEqual(peer.recv(len(data), socket.MSG_WAITALL), data)
                        peer.sendall(b"OK")
                        self.assertEqual(client.recv(2, socket.MSG_WAITALL), b"OK")
