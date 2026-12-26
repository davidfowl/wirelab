"""Check the second socket with real unbuffered reads and synthetic reports."""
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from ..capture import Peer, shutdown
from .capture import LIMIT, Receipt

HEAD = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 4\r\n\r\n"


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        client, self.server = socket.socketpair()
        self.addCleanup(self.server.close)
        self.addCleanup(client.close)
        client.settimeout(1)
        self.reader = client.makefile("rb", buffering=0)
        self.addCleanup(self.reader.close)
        self.peer = Peer(client, dict(sends=[[1, 2]]))
        self.active = [None, (self.peer, self.reader, "trailers"), None]
        self.receipt = Receipt()

    def wrong_order(self):
        # Exercise the real read_result failure, then collect the other two
        # reports and take the extra socket sample before trial returns.
        def schedule(*args):
            return shutdown.staggered_result(None, self.active, True, monotonic(), 0, (1, 2, 3))

        def staggered(proc, active, *args):
            shutdown.read_result(proc, self.peer, "trailers", False)

        lines = [b"failed", b"complete 1", b"stopped TimedOut 0"]
        with (TemporaryDirectory() as tmp,
              patch.object(shutdown, "schedule", schedule),
              patch.object(shutdown, "staggered_result", staggered),
              patch.object(shutdown, "control_line", side_effect=lines)):
            row = self.receipt.capture("unused", Path(tmp) / "missing", 0, "none")
        self.assertEqual(row["verdict"], {"error": "host control expected b'complete 1', got b'failed'"})
        self.assertLessEqual(row["rejected"], row["reports"][-1][1])
        self.assertLessEqual(row["reports"][-1][1], row["receipt"]["diagnostic"])
        return row["receipt"]

    def test_late_complete_reply_cannot_erase_failure(self):
        self.server.sendall(HEAD + b"done")
        self.server.shutdown(socket.SHUT_WR)
        result = self.wrong_order()
        self.assertEqual(result["wire"].encode("latin1"), HEAD + b"done")
        self.assertEqual(result["end"], "eof")

    def test_diagnostic_error_cannot_replace_failure(self):
        with patch("select.select", side_effect=ValueError("descriptor unavailable")):
            result = self.wrong_order()
        self.assertEqual(result["end"], "ValueError")

    def test_resume_after_portable_body_mismatch(self):
        self.peer.sendall(b"tail")
        self.server.sendall(HEAD + b"oopsmore")
        self.server.shutdown(socket.SHUT_WR)
        self.receipt.original = shutdown.finish
        with self.assertRaisesRegex(ValueError, "wire data differs"):
            self.receipt.finish(self.peer, self.reader, "trailers", False)
        self.assertEqual(self.receipt.data, HEAD + b"oops")
        self.receipt.after_rejection(self.active, monotonic())
        self.assertEqual(self.receipt.data, HEAD + b"oopsmore")
        self.assertEqual(self.receipt.log["end"], "eof")

    def test_timeout_is_distinct_from_empty_eof(self):
        self.peer.sendall(b"tail")
        self.receipt.after_rejection(self.active, monotonic())
        self.assertEqual(self.receipt.log["end"], "timeout")
        self.assertEqual(self.receipt.data, b"")

    def test_no_read_before_final_send_returns(self):
        self.server.sendall(b"x")
        self.receipt.after_rejection(self.active, monotonic())
        self.peer.events["sends"].append([3])
        self.receipt.after_rejection(self.active, monotonic())
        self.assertEqual(self.receipt.log, {"end": "unobserved"})
        self.assertEqual(self.reader.read(1), b"x")

    def test_diagnostic_read_is_bounded(self):
        self.peer.sendall(b"tail")
        self.server.sendall(b"a" * 1024 + b"x")
        self.receipt.after_rejection(self.active, monotonic())
        self.assertEqual(LIMIT, 1024)
        self.assertEqual(self.receipt.data, b"a" * 1024)
        self.assertEqual(self.receipt.log["end"], "limit")
        self.assertEqual(self.reader.read(1), b"x")
