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
        reader.read.return_value = b"x" * (8 << 20)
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
            schedule(["adapter"])
        self.assertEqual(reports, expected)

    def test_single_stop(self):
        done = ("Drained", ("Completed",))
        self.exercise(outcomes.stopping_upload, [done])
        self.exercise(outcomes.stopping_reply, [done, ("TimedOut", ("Cancelled",))])
