"""The reporting pipe accepts a single stop even when the client finishes later."""
import unittest
from unittest.mock import MagicMock, patch

from tests.library import outcomes


class Driver(unittest.TestCase):
    def exercise(self, schedule, expected):
        # Reject a second command even if the OS pipe would accept it.
        host = object.__new__(outcomes.Server)
        host.connect = MagicMock()
        peer = host.connect.return_value.__enter__.return_value
        reader = peer.makefile.return_value.__enter__.return_value
        reader.readline.return_value = b"\r\n"

        # Return the wire representation for the actual requested route.
        # A fixed body and the same bytes in 64 KiB chunks differ on the wire.
        def read_reply():
            request, = host.connect.call_args.args
            if request == outcomes.GET % b"/large":
                return b"x" * (8 << 20)
            self.assertEqual(request, outcomes.GET % b"/pieces/large")
            block = b"x" * 65536
            return (b"10000\r\n" + block + b"\r\n") * 128 + b"0\r\n\r\n"

        reader.read.side_effect = read_reply
        host.child = MagicMock()
        host.child.wait.return_value = 0
        reports = []
        commands = []

        def send(word):
            if commands:
                raise BrokenPipeError("adapter already stopped")
            commands.append(word)

        def wait(result, *events):
            self.assertEqual(commands, ["stop"])
            reports.append((result, events))
            commands.clear()

        host.tell = send
        host.wait_stopped = wait
        with patch.object(outcomes, "Server", return_value=host), \
             patch.object(outcomes, "read_head"), patch.object(outcomes, "read_ok"), \
             patch.object(outcomes.threading, "Event"):
            self.assertEqual(schedule(["adapter"]), len(expected))
        self.assertEqual(reports, expected)
        if schedule is outcomes.stopping_reply:
            routes = [outcomes.GET % path for path in (b"/large", b"/pieces/large")]
            self.assertEqual([call.args[0] for call in host.connect.call_args_list], routes * 2)
            self.assertEqual(reader.read.call_count, 2)

    def test_single_stop(self):
        done = ("Drained", ("Completed",))
        self.exercise(outcomes.stopping_upload, [done])
        expired = ("TimedOut", ("Cancelled",))
        self.exercise(outcomes.stopping_reply, [done, done, expired, expired])
