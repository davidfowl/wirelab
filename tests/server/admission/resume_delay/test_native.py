"""Exercise the real detach and restore, with test-only native synchronization."""
import errno
from pathlib import Path
import subprocess
import sysconfig
import tempfile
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

    def wrapped(self, source, *symbols, flags=()):
        path = self.work / (self._testMethodName + ".so")
        subprocess.run(["cc", "-std=c11", "-shared", "-fPIC", "-pthread", *flags,
                        "-I", sysconfig.get_path("include"),
                        *("-Wl,--wrap=" + symbol for symbol in symbols),
                        str(Path(__file__).with_name("helper.c")), "-x", "c", "-", "-o", str(path)],
                       input=source, text=True, check=True, timeout=60)
        return native.load(path)

    def sample(self, pause):
        begin = time.monotonic_ns()
        cpu_begin = time.thread_time_ns()
        entry, deadline, woke, before, after, cpu = pause()
        cpu_end = time.thread_time_ns()
        end = time.monotonic_ns()
        self.assertLessEqual(begin, entry)
        self.assertEqual(deadline - entry, 30_000_000)
        self.assertLessEqual(deadline, woke)
        self.assertLessEqual(woke, before)
        self.assertLessEqual(before, after)
        self.assertLessEqual(after, end)
        self.assertLessEqual(0, cpu)
        self.assertLessEqual(cpu, cpu_end - cpu_begin)
        return before - woke, after - before

    def test_deadline(self):
        self.sample(native.load(self.lib))

    def hold(self, inside):
        # After sampling 'woke', start a competing thread and wait until it
        # owns the GIL. Synchronize the start of its hold either within the
        # restore call or before sampling 'before'. Each DSO runs once.
        return self.sample(self.wrapped("""
#include <Python.h>
#include <pthread.h>
#include <errno.h>
#include <time.h>
static pthread_barrier_t gate;
static pthread_t thread;
static int monotonic;
static void *holder(void *ignored) {
    PyGILState_STATE state = PyGILState_Ensure();
    pthread_barrier_wait(&gate);
    pthread_barrier_wait(&gate);
    struct timespec delay = { .tv_nsec = 120000000 };
    while (nanosleep(&delay, &delay) && errno == EINTR) {}
    PyGILState_Release(state);
    return NULL;
}
int __real_clock_gettime(clockid_t, struct timespec *);
int __wrap_clock_gettime(clockid_t clock, struct timespec *out) {
    int result = __real_clock_gettime(clock, out);
    if (clock == CLOCK_MONOTONIC && ++monotonic == 2) {
        if (pthread_barrier_init(&gate, NULL, 2) || pthread_create(&thread, NULL, holder, NULL)) {
            errno = EAGAIN;
            return -1;
        }
        pthread_barrier_wait(&gate);
        if (!INSIDE) {
            pthread_barrier_wait(&gate);
            pthread_join(thread, NULL);
        }
    } else if (clock == CLOCK_MONOTONIC && monotonic == 4) {
        if (INSIDE) pthread_join(thread, NULL);
        pthread_barrier_destroy(&gate);
    }
    return result;
}
void __real_PyEval_RestoreThread(PyThreadState *);
void __wrap_PyEval_RestoreThread(PyThreadState *state) {
    if (INSIDE && monotonic >= 3)
        pthread_barrier_wait(&gate);
    __real_PyEval_RestoreThread(state);
}
""", "clock_gettime", "PyEval_RestoreThread", flags=[f"-DINSIDE={int(inside)}"]))

    def test_competing_holder(self):
        _, bracket = self.hold(True)
        self.assertGreaterEqual(bracket, 120_000_000)

    def test_outside_holder(self):
        # No wall-time ceiling. Unrelated scheduling can lengthen either span.
        outside, _ = self.hold(False)
        self.assertGreaterEqual(outside, 120_000_000)

    def test_inner_cpu_samples(self):
        pause = self.wrapped("""
#include <Python.h>
#include <time.h>
#include <errno.h>
static int phase;
int __real_clock_gettime(clockid_t, struct timespec *);
int __wrap_clock_gettime(clockid_t clock, struct timespec *out) {
    ++phase;
    if ((phase == 4 || phase == 6) && clock == CLOCK_THREAD_CPUTIME_ID) {
        out->tv_sec = 5;
        out->tv_nsec = phase * 1234;
        return 0;
    }
    if (phase == 1 || phase == 2 || phase == 3 || phase == 7)
        return __real_clock_gettime(clock, out);
    errno = EINVAL;
    return -1;
}
void __real_PyEval_RestoreThread(PyThreadState *);
void __wrap_PyEval_RestoreThread(PyThreadState *state) {
    ++phase;
    __real_PyEval_RestoreThread(state);
}
""", "clock_gettime", "PyEval_RestoreThread")
        self.assertEqual(pause()[5], 2468)

    def test_restore_on_sleep_error(self):
        pause = self.wrapped("""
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
""", "clock_nanosleep")
        with self.assertRaises(OSError) as result:
            pause()
        self.assertEqual(result.exception.errno, errno.EIO)
        self.sample(native.load(self.lib))
