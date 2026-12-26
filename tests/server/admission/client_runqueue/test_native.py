"""Exercise per-thread schedstat reads and their placement around restoration."""
from concurrent.futures import ThreadPoolExecutor
import errno
from pathlib import Path
import subprocess
import sysconfig
import tempfile
import threading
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

    def test_overlapping_calls(self):
        pause = native.load(self.lib)
        gate = threading.Barrier(4, timeout=10)
        stat = Path("/proc/thread-self/schedstat")

        def run(_):
            gate.wait()
            lower = int(stat.read_text().split()[1])
            begin = time.monotonic_ns()
            cpu_start = time.thread_time_ns()
            entry, deadline, woke, lo, hi, cpu, first, last = pause()
            cpu_end = time.thread_time_ns()
            end = time.monotonic_ns()
            upper = int(stat.read_text().split()[1])
            self.assertTrue(begin <= entry < deadline <= woke <= lo <= hi <= end)
            self.assertEqual(deadline - entry, 30_000_000)
            self.assertTrue(0 <= cpu <= cpu_end - cpu_start)
            self.assertTrue(lower <= first <= last <= upper)
            return entry, hi

        with ThreadPoolExecutor(4) as pool:
            spans = sorted(pool.map(run, range(4)))
        self.assertTrue(any(b < a_end for (_, a_end), (b, _) in zip(spans, spans[1:])))

    def wrapped(self, source, *symbols):
        path = self.work / (self._testMethodName + ".so")
        subprocess.run(["cc", "-std=c11", "-shared", "-fPIC",
                        "-I", sysconfig.get_path("include"),
                        *("-Wl,--wrap=" + symbol for symbol in ("pread", "pread64", *symbols)),
                        str(Path(__file__).with_name("helper.c")), "-x", "c", "-", "-o", str(path)],
                       input=source + """
// Python.h can redirect pread to pread64 via _FILE_OFFSET_BITS.
ssize_t __wrap_pread64(int fd, void *buf, size_t len, off_t offset) {
    return __wrap_pread(fd, buf, len, offset);
}
""", text=True, check=True, timeout=60)
        return native.load(path)

    def test_read_order_and_column(self):
        pause = self.wrapped(r"""
#include <Python.h>
#include <errno.h>
#include <time.h>
static int phase;
int __real_clock_gettime(clockid_t, struct timespec *);
int __wrap_clock_gettime(clockid_t clock, struct timespec *out) {
    ++phase;
    if (clock != ((phase == 4 || phase == 8) ? CLOCK_THREAD_CPUTIME_ID : CLOCK_MONOTONIC)) {
        errno = EINVAL;
        return -1;
    }
    return __real_clock_gettime(clock, out);
}
void __real_PyEval_RestoreThread(PyThreadState *);
void __wrap_PyEval_RestoreThread(PyThreadState *state) {
    ++phase;
    __real_PyEval_RestoreThread(state);
}
ssize_t __wrap_pread(int fd, void *buf, size_t len, off_t offset) {
    ++phase;
    if ((phase != 5 && phase != 7) || offset != 0) {
        errno = EINVAL;
        return -1;
    }
    return snprintf(buf, len, "123 %d 456\n", phase);
}
""", "clock_gettime", "PyEval_RestoreThread")
        self.assertEqual(pause()[6:], (5, 7))

    def test_errors_are_not_zero(self):
        pause = self.wrapped(r"""
#include <Python.h>
#include <errno.h>
ssize_t __wrap_pread(int fd, void *buf, size_t len, off_t offset) {
    static int calls;
    switch (++calls) {
    case 1: errno = EIO; return -1;
    case 2: return snprintf(buf, len, "1 0 2\n");
    case 3: return snprintf(buf, len, "1 x 2\n");
    case 4: return snprintf(buf, len, "0 0 0\n");
    case 5: return snprintf(buf, len, "1 9223372036854775808 2\n");
    default: return snprintf(buf, len, "1 0 2\n");
    }
}
""")
        for expected in (errno.EIO, errno.EIO, errno.ENODATA, errno.EOVERFLOW):
            with self.assertRaises(OSError) as error:
                pause()
            self.assertEqual(error.exception.errno, expected)
        self.assertEqual(pause()[6:], (0, 0))
