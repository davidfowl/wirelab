"""Native timestamps, thread overlap, and deterministic syscall fault controls."""
from concurrent.futures import ThreadPoolExecutor
import errno
from pathlib import Path
import subprocess
import tempfile
from threading import Barrier
import time
import unittest

from . import native


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.lib = native.build(cls.work)

    def sample(self, pause):
        begin = time.monotonic_ns()
        entry, deadline, returned = pause()
        end = time.monotonic_ns()
        self.assertLessEqual(begin, entry)
        self.assertEqual(deadline - entry, 30_000_000)
        self.assertLessEqual(deadline, returned)
        self.assertLessEqual(returned, end)
        return returned - deadline, end - returned

    def test_deadline(self):
        self.sample(native.load(self.lib))

    def test_holds(self):
        before, _ = self.sample(native.control(self.lib, "before"))
        _, after = self.sample(native.control(self.lib, "after"))
        # Scheduling can increase either interval. Only check the injected floor.
        self.assertGreaterEqual(before, native.HOLD_NS)
        self.assertGreaterEqual(after, native.HOLD_NS)
        with self.assertRaises(ValueError):
            native.control(self.lib, "unknown")

    def test_native_calls_overlap(self):
        pause = native.control(self.lib, "before")
        ready = Barrier(2, timeout=5)

        def worker():
            ready.wait()
            return pause()

        # A second thread entering C before the first marker demonstrates
        # overlap without using a wall-time ceiling for the whole operation.
        with ThreadPoolExecutor(2) as pool:
            for _ in range(3):
                a, b = [pool.submit(worker) for _ in range(2)]
                left, right = a.result(), b.result()
                if max(left[0], right[0]) < min(left[2], right[2]):
                    return
        self.fail("no overlapping calls observed")

    def test_eintr_and_error_number(self):
        # Interrupt twice, then check both retries kept the same absolute
        # deadline. Make errno disagree with the final return code.
        source = self.work / "interrupt.c"
        source.write_text("""
#define _POSIX_C_SOURCE 200809L
#include <time.h>
#include <errno.h>
int __wrap_clock_nanosleep(clockid_t clock, int flags, const struct timespec *t,
                           struct timespec *remaining) {
    static int calls;
    static struct timespec first;
    if (clock != CLOCK_MONOTONIC || flags != TIMER_ABSTIME) return EINVAL;
    if (!calls) first = *t;
    if (t->tv_sec != first.tv_sec || t->tv_nsec != first.tv_nsec) return ERANGE;
    errno = EPERM;
    return ++calls <= 2 ? EINTR : EIO;
}
""")
        altered = self.work / "interrupt.so"
        subprocess.run(["cc", "-std=c11", "-shared", "-fPIC", "-Wl,--wrap=clock_nanosleep",
                        str(Path(__file__).with_name("helper.c")), str(source), "-o", str(altered)],
                       check=True, timeout=60)
        with self.assertRaises(OSError) as result:
            native.load(altered)()
        self.assertEqual(result.exception.errno, errno.EIO)
