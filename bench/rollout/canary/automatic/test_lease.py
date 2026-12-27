"""Check the switch from outside the CLI, including while its owner is stopped."""
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest


class LeaseTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "attempts.log").touch()
        self.flag = root / "enabled"
        self.child = self.enterContext(subprocess.Popen(
            [sys.executable, "-B", "-m", __package__ + ".watch", root, "--window", "0.5"],
            stdout=subprocess.PIPE, text=True))
        self.addCleanup(self.cleanup_child)
        until = monotonic() + 3
        while not self.flag.exists() and self.child.poll() is None and monotonic() < until:
            sleep(.002)
        self.assertTrue(self.flag.exists(), "monitor did not arm")

    def cleanup_child(self):
        if self.child.poll() is None:
            self.child.send_signal(signal.SIGCONT)
            self.child.terminate()
            try:
                self.child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.child.kill()

    def test_expiry_while_stopped(self):
        self.child.send_signal(signal.SIGSTOP)
        until = monotonic() + 1
        while not os.waitid(os.P_PID, self.child.pid, os.WSTOPPED | os.WNOHANG):
            self.assertLess(monotonic(), until, "monitor did not stop")
            sleep(.002)
        self.assertTrue(self.flag.exists(), "lease ended before the pause")
        until = monotonic() + 2
        while self.flag.exists() and monotonic() < until:
            sleep(.002)
        self.assertIsNone(self.child.poll())
        self.assertFalse(self.flag.exists(), "sampling stayed enabled while the monitor was stopped")

        self.child.send_signal(signal.SIGCONT)
        until = monotonic() + 2
        while self.child.poll() is None:
            self.assertFalse(self.flag.exists(), "monitor rearmed on resume")
            self.assertLess(monotonic(), until, "monitor did not exit on resume")
            sleep(.001)
        output, _ = self.child.communicate(timeout=1)
        self.assertEqual((self.child.returncode, output.strip()), (0, "Sampling off (deadline)"))
        self.assertFalse(self.flag.exists())

    def test_replacement_belongs_to_new_owner(self):
        other = self.flag.with_name("replacement")
        other.write_bytes(b"new owner")
        identity = other.stat()
        other.replace(self.flag)
        output, _ = self.child.communicate(timeout=2)
        self.assertTrue(self.flag.exists(), "old monitor removed the replacement")
        self.assertTrue(os.path.samestat(identity, self.flag.stat()))
        self.assertEqual(self.flag.read_bytes(), b"new owner")
        self.assertEqual((self.child.returncode, output.strip()), (0, "Sampling off (manual)"))


class PublicationTests(unittest.TestCase):
    def test_resume_after_guard_checks_enabled(self):
        """TLC trace. The delayed monitor already passed the deadline check."""
        from unittest.mock import patch
        from . import lease

        root = Path(self.enterContext(TemporaryDirectory()))
        staged, flag = root / "staged", root / "enabled"
        staged.touch()
        owns = lease.owns
        resumed = False

        def resume(path, identity):
            nonlocal resumed
            found = owns(path, identity)
            if path == flag:
                resumed = True
                self.assertFalse(found)
                try:
                    os.link(staged, flag)
                except FileNotFoundError:
                    pass
            return found

        with patch.object(lease, "owns", resume):
            lease.disarm(staged, staged.stat())
        self.assertTrue(resumed)
        self.assertFalse(staged.exists())
        self.assertFalse(flag.exists(), "monitor published after cleanup checked the flag")
