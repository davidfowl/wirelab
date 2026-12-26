"""Trace observer regressions. Thread IDs and addresses are normalized."""
import unittest

from tests.library.rattle_startup import verify_trace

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
