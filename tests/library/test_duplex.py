"""Kernel state and host outcome checks for duplex timeout reports (#436)."""
from contextlib import nullcontext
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
            with mock.patch.object(duplex, "timeout_report") as probe:
                duplex.blocked(port, "blood")
                probe.assert_not_called()
            for library in ("csharp", "rattle", "rust"):
                with self.assertRaisesRegex(ValueError, "still open"):
                    duplex.blocked(port, library)
            with mock.patch.object(duplex, "kernel", return_value=("01", 2, 0)), self.assertRaisesRegex(ValueError, "still open"):
                duplex.blocked(port, "blood")


def report(body=b"0 0 0 0 5 0"):
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body


@mock.patch.object(duplex, "BLOCKED_BYTES", 16)
@mock.patch.object(duplex, "kernel", lambda *_: ("01", 2, 0))
class TimeoutReport(unittest.TestCase):
    def test_send_and_receive_failures_still_fail_with_host_totals(self):
        for operation in ("sendall", "recv"):
            stalled, probe = mock.MagicMock(), mock.MagicMock()
            getattr(stalled, operation).side_effect = TimeoutError
            probe.recv.side_effect = [report()[:18], report()[18:], b""]
            with (self.subTest(operation=operation),
                  mock.patch.object(duplex.socket, "socket", side_effect=[nullcontext(stalled), nullcontext(probe)]),
                  self.assertRaisesRegex(ValueError, f"client {operation} timed out.*BodyTimeout=5 ResponseTimeout=0")):
                duplex.blocked(1234, "blood")
            probe.sendall.assert_called_once_with(duplex.request(b"GET", b"/outcomes", duplex.CLOSE))

    def test_deadline_spans_connection_write_and_partial_reads(self):
        probe = mock.MagicMock()
        probe.recv.return_value = b"x"
        with (mock.patch.object(duplex.socket, "socket", return_value=nullcontext(probe)),
              mock.patch.object(duplex.time, "monotonic", side_effect=[8, 8, 8.5, 9, 10])):
            detail = duplex.timeout_report(1234, "sendall", 0)
        self.assertIn("client sendall timed out at 8.00s", detail)
        self.assertIn("unavailable (TimeoutError)", detail)
        self.assertEqual([c.args[0] for c in probe.settimeout.call_args_list], [2, 1.5, 1])
        probe.recv.assert_called_once()

    def test_unavailable_report_does_not_replace_client_failure(self):
        for part in (ConnectionRefusedError(), report(b"0 0"), report(b"0 0 0 0 x 0"), b"x" * duplex.REPORT_BYTES):
            stalled, probe = mock.MagicMock(), mock.MagicMock()
            stalled.sendall.side_effect = TimeoutError
            probe.recv.side_effect = [part, b""]
            with (self.subTest(reason=type(part).__name__),
                  mock.patch.object(duplex.socket, "socket", side_effect=[nullcontext(stalled), nullcontext(probe)]),
                  self.assertRaisesRegex(ValueError, "client sendall timed out.*unavailable")):
                duplex.blocked(1234, "blood")

    def test_clean_end_makes_no_extra_request(self):
        peer = mock.MagicMock()
        peer.recv.return_value = b""
        with mock.patch.object(duplex.socket, "socket", return_value=nullcontext(peer)) as create:
            duplex.blocked(1234, "blood")
        create.assert_called_once()

    def test_filtered_cases_report_only_the_exchanges_that_ran(self):
        previous = mock.MagicMock()
        blocked = mock.MagicMock(side_effect=ValueError("timeout"))
        cases = {"body": [("prior", previous), ("unread", blocked)]}
        with (mock.patch.object(duplex, "blocked", blocked), mock.patch.object(duplex, "CASES", cases),
              mock.patch.object(duplex, "host", return_value=nullcontext(1234))):
            for selected, before in ((None, 1), ([blocked], 0)):
                with self.subTest(before=before), self.assertRaisesRegex(ValueError, f"{before} earlier body cases"):
                    duplex.run("blood", only=selected, report=mock.MagicMock())


if __name__ == "__main__":
    unittest.main()
