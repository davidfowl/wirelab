"""Replay synthetic nginx notice lines without launching the proxy."""
import unittest

from .outcome import notices


def line(pid, message, level="notice", tid=0):
    # The pinned build omits --with-threads, so its log prefix uses PID#0.
    return f"2026/12/30 02:30:00 [{level}] {pid}#{tid}: {message}\n"


START = (line(40, "start worker process 41")
         + line(40, "signal 1 (SIGHUP) received from 39, reconfiguring")
         + line(40, "reconfiguring")
         + line(40, "start worker processes")
         + line(40, "start worker process 42"))
GRACE = line(41, "gracefully shutting down")
EXIT = line(41, "exiting") + line(41, "exit")
REAP = line(40, "worker process 41 exited with code 0")


class Notices(unittest.TestCase):
    def test_old_worker_reaped_by_master(self):
        child = line(40, "signal 17 (SIGCHLD) received from 41")
        workers, events = notices(START + GRACE + EXIT + child + REAP, 40)
        self.assertEqual(workers, ["41", "42"])
        self.assertEqual(events, {"41": ["gracefully shutting down", "exiting", "exit", "retired"],
                                  "42": []})

    def test_zero_exit_alone_fast_exit_and_wrong_order(self):
        for messages in ("", EXIT, GRACE, EXIT + GRACE):
            with self.subTest(messages=messages), self.assertRaisesRegex(ValueError, "unclean exit"):
                notices(START + messages + REAP, 40)

    def test_incomplete_master_line_cannot_retire_worker(self):
        for length in range(len(REAP)):
            with self.subTest(length=length):
                _, events = notices(START + GRACE + EXIT + REAP[:length], 40)
                self.assertNotIn("retired", events["41"])

    def test_wrong_master_even_if_thread_id_matches(self):
        other = line(99, "worker process 41 exited with code 0", tid=40)
        _, events = notices(START + GRACE + EXIT + other, 40)
        self.assertNotIn("retired", events["41"])

    def test_worker_ids_cannot_be_combined(self):
        with self.assertRaisesRegex(ValueError, "unclean exit"):
            notices(START + GRACE + line(42, "exiting") + line(41, "exit") + REAP, 40)
        with self.assertRaisesRegex(ValueError, "unknown worker"):
            notices(START + line(43, "gracefully shutting down"), 40)

    def test_nonzero_or_signaled_exit(self):
        with self.assertRaisesRegex(ValueError, "unsuccessful worker exit"):
            notices(START + GRACE + EXIT + line(40, "worker process 41 exited with code 2"), 40)
        for signal in ("9", "11 (core dumped)"):
            with self.subTest(signal=signal), self.assertRaises(ValueError):
                notices(START + GRACE + line(40, f"worker process 41 exited on signal {signal}", "alert"), 40)

    def test_termination_during_grace(self):
        for pid in (40, 41):
            signal = line(pid, "signal 15 (SIGTERM) received from 39, exiting")
            with self.assertRaisesRegex(ValueError, "fast termination"):
                notices(START + GRACE + signal + EXIT + REAP, 40)

    def test_worker_alert_before_zero_exit(self):
        with self.assertRaises(ValueError):
            notices(START + GRACE + line(41, "aborting", "alert") + EXIT + REAP, 40)
