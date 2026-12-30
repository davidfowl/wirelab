"""Exercise the canary monitor with the same seven fields as nginx.conf.in."""
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest

from .watch import watch

LOCAL = "local 0 - 200 12 0.000 -\n"
CANDIDATE = "candidate 1 200 200 12 0.002 0.001\n"


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.log = self.root / "attempts.log"
        self.log.touch()
        self.flag = self.root / "enabled"

    def observe(self, action, expected, window=3.0):
        result = Future()

        def run():
            try:
                result.set_result(watch(self.root, window=window))
            except Exception as error:
                result.set_exception(error)

        start = monotonic()
        worker = Thread(target=run, daemon=True)
        worker.start()
        while not self.flag.exists() and not result.done() and monotonic() - start < 2:
            sleep(.001)
        self.assertTrue(self.flag.exists(), "monitor did not arm")
        action()
        self.assertEqual(result.result(timeout=window + 1), expected)
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive())
        self.assertFalse(self.flag.exists())

    def test_existing_owner(self):
        self.flag.write_text("owner")
        with self.assertRaises(ValueError):
            watch(self.root, window=.1)
        self.assertEqual(self.flag.read_text(), "owner")

    def test_stale_log(self):
        self.log.write_text(LOCAL)
        with self.assertRaises(ValueError):
            watch(self.root, window=.1)
        self.assertEqual(self.log.read_text(), LOCAL)
        self.assertFalse(self.flag.exists())

    def test_valid_through_deadline(self):
        start = monotonic()
        self.observe(lambda: self.log.write_text(LOCAL + CANDIDATE), "deadline", window=.25)
        self.assertGreaterEqual(monotonic() - start, .25)

    def test_fallback_despite_successful_reply(self):
        rows = LOCAL + CANDIDATE + "fallback 1 502 200 12 0.001 0.001\n"
        self.observe(lambda: self.log.write_text(rows), "fallback")

    def test_invalid_metadata(self):
        for row in ("candidate 1 200 200 11 0.001 0.001", "local 0 - 503 12 0.001 -",
                    "candidate 1 503 200 12 0.001 0.001", "candidate 1 200"):
            with self.subTest(row=row):
                self.log.write_text("")
                self.observe(lambda: self.log.write_text(row + "\n"), "invalid")

    def halves(self, row, pause):
        with self.log.open("a", buffering=1) as log:
            log.write(LOCAL)
            for cut in (1, 7, len(row) - 1):
                log.write(row[:cut])
                log.flush()
                sleep(pause)
                log.write(row[cut:])
                log.flush()

    def test_record_seen_in_two_parts(self):
        self.observe(lambda: self.halves(CANDIDATE, .02), "deadline", window=.5)

    def test_fallback_seen_in_two_parts(self):
        self.observe(lambda: self.halves("fallback 1 502 200 12 0.001 0.001\n", .02), "fallback")

    def test_record_that_never_ends(self):
        self.observe(lambda: self.log.write_text(LOCAL + "local 0"), "invalid")

    def test_record_too_long(self):
        self.observe(lambda: self.log.write_text("x" * 300), "invalid")

    def test_log_deleted(self):
        self.observe(self.log.unlink, "log-lost")

    def test_log_replaced(self):
        other = self.root / "replacement"
        other.touch()
        self.observe(lambda: other.replace(self.log), "log-lost")

    def test_manual_stop(self):
        self.observe(self.flag.unlink, "manual")

    def test_window_limits(self):
        for window in (0, -1, float("nan"), float("inf")):
            with self.subTest(window=window), self.assertRaises(ValueError):
                watch(self.root, window=window)
            self.assertFalse(self.flag.exists())

    def test_terminate_disarms_cli(self):
        import subprocess
        import sys

        with subprocess.Popen([sys.executable, "-B", "-m", __package__ + ".watch", self.root,
                               "--window", "20"], stdout=subprocess.PIPE, text=True) as child:
            try:
                until = monotonic() + 3
                while not self.flag.exists() and child.poll() is None and monotonic() < until:
                    sleep(.002)
                self.assertTrue(self.flag.exists())
                child.terminate()
                output, _ = child.communicate(timeout=2)
                self.assertFalse(self.flag.exists())
                self.assertEqual((child.returncode, output.strip()), (0, "Sampling off (manual)"))
            finally:
                if child.poll() is None:
                    child.kill()
