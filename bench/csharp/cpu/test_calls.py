from contextlib import ExitStack
import os
import select
import subprocess
import sys
import unittest

from .calls import count_calls, parse_summary


SAMPLE = """    calls    errors syscall
--------- --------- ----------------
       10           epoll_wait
       12         2 recvfrom
--------- --------- ----------------
       22         2 total
"""


class CallTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(parse_summary(SAMPLE), {"epoll_wait": [10, 0], "recvfrom": [12, 2]})
        self.assertEqual(parse_summary(SAMPLE.replace(" 2 ", "   "))["recvfrom"], [12, 0])

    def test_reject_incomplete_or_inconsistent_summary(self):
        for bad in ("", SAMPLE.split("22")[0], SAMPLE.replace("22", "23"),
                    SAMPLE.replace("2 total", "1 total"), SAMPLE.replace("2 recvfrom", "15 recvfrom"),
                    SAMPLE.replace("epoll_wait", "recvfrom"), SAMPLE.replace("recvfrom", "not/a/name")):
            with self.subTest(summary=bad), self.assertRaises(ValueError):
                parse_summary(bad)

    def test_reject_invalid_process_lists_before_launch(self):
        for pids in ([], [0], [1], [-1], [2, 2], ["2"]):
            with self.assertRaises(ValueError), count_calls(pids):
                self.fail("invalid process list")

    @unittest.skipUnless(os.environ.get("WIRELAB_TEST_STRACE") == "1", "needs Linux strace attachment")
    def test_existing_threads_and_detach(self):
        worker = """
import os, sys, threading

def run():
    print('ready', flush=True)
    for line in sys.stdin:
        for _ in range(int(line)):
            os.getpid()
        print('done', flush=True)

t = threading.Thread(target=run)
t.start()
t.join()
"""
        def expect(child, message):
            self.assertTrue(select.select([child.stdout], [], [], 5)[0])
            self.assertEqual(child.stdout.readline(), message + "\n")

        with ExitStack() as stack:
            children = []
            for _ in range(2):
                child = stack.enter_context(subprocess.Popen(
                    [sys.executable, "-c", worker], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                stack.callback(child.kill)
                expect(child, "ready")
                children.append(child)
            pids = [child.pid for child in children]
            for n in (100, 300):
                with count_calls(pids) as counts:
                    for child in children:
                        print(n, file=child.stdin, flush=True)
                        expect(child, "done")
                self.assertEqual(counts["getpid"], [2*n, 0])
            with self.assertRaises(LookupError), count_calls(pids):
                raise LookupError
            for child in children:
                print(1, file=child.stdin, flush=True)
                expect(child, "done")
