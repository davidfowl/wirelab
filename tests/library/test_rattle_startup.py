"""Trace observer regressions. Thread IDs and addresses are normalized."""
from contextlib import ExitStack
import os
import select
import socket
import subprocess
import sys
import unittest

from tests.library.rattle_startup import verify_handback, verify_room, verify_trace

SPAWN = """11 mmap(NULL, 8400896, PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_STACK, -1, 0) = 0x10000
11 clone(child_stack=0x20000, flags=CLONE_VM|CLONE_THREAD) = 12
"""
EXIT = "12 exit(0 <unfinished ...>\n"
GROUP = "11 exit_group(1 <unfinished ...>\n"


class StartupTraceTests(unittest.TestCase):
    def test_split_exit_lines(self):
        verify_trace(SPAWN + EXIT + GROUP + "12 <... exit resumed>) = ?\n", 1)

    def test_group_exit_can_mask_late_worker(self):
        with self.assertRaisesRegex(ValueError, "child exits"):
            verify_trace(SPAWN + GROUP + EXIT, 1)

    def test_worker_identity(self):
        with self.assertRaisesRegex(ValueError, "child exits"):
            verify_trace(SPAWN + "13 exit(0) = ?\n" + GROUP, 1)

    def test_waiting_in_accept(self):
        with self.assertRaisesRegex(ValueError, "accept before"):
            verify_trace(SPAWN + "12 accept4(3, <unfinished ...>\n" + EXIT + GROUP, 1)
        with self.assertRaisesRegex(ValueError, "accept before"):
            verify_trace(SPAWN + "12 epoll_wait(4, <unfinished ...>\n" + EXIT + GROUP, 1)


ROOM = """11 listen(3, 128) = 0
11 epoll_create1(EPOLL_CLOEXEC) = 4
11 eventfd2(1, EFD_CLOEXEC) = 5
"""


class RoomTests(unittest.TestCase):
    def test_setup_and_listener_registration(self):
        verify_room(ROOM, False)
        with self.assertRaisesRegex(ValueError, "listener copies"):
            verify_room(ROOM, True)
        with self.assertRaisesRegex(ValueError, "eventfd2"):
            verify_room(ROOM.split("11 eventfd2")[0], False)
        setup = ROOM + "11 fcntl(3, F_DUPFD_CLOEXEC, 3) = 6\n"
        verify_room(setup + "11 epoll_ctl(4, EPOLL_CTL_ADD, 5, {}) = 0\n", True)
        for fd in (3, 6):
            with self.assertRaisesRegex(ValueError, "watched listener"):
                verify_room(setup + f"11 epoll_ctl(4, EPOLL_CTL_ADD, {fd}, {{}}) = 0\n", True)

    @unittest.skipUnless(sys.platform == "linux", "live descriptor table needs Linux")
    def test_live_descriptor_controls(self):
        with ExitStack() as stack:
            poll = stack.enter_context(select.epoll())
            bell = os.eventfd(0)
            stack.callback(os.close, bell)
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            for fd in (None, poll.fileno(), bell, listener.fileno()):
                with self.subTest(fd=fd):
                    self.inspect_child(fd)

    def inspect_child(self, fd):
        # The child waits for EOF. Inspect it before the OS closes its files.
        script = "import sys; print('ready', flush=True); sys.stdin.read()"
        with subprocess.Popen([sys.executable, "-S", "-c", script], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, pass_fds=() if fd is None else (fd,)) as proc:
            self.assertEqual(proc.stdout.readline(), b"ready\n")
            if fd is None:
                self.assertEqual(verify_handback(str(proc.pid)), 0)
            else:
                with self.assertRaisesRegex(ValueError, "descriptors after join"):
                    verify_handback(str(proc.pid))
