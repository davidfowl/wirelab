"""Exercise the staged switch without signalling a host process."""
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import switch


class SwitchTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "nginx.conf"
        self.original = switch.route(8080, 8100)
        self.config.write_text(self.original)
        (self.root / "nginx.pid").write_text(str(os.getpid()))
        self.args = self.root, os.getpid(), 8080, 8100, 8101
        pins = switch.driver.BASE / switch.RC10[:8] / "interop/SHA256SUMS"
        digest, = [line.split()[0] for line in pins.read_text().splitlines()
                   if line.endswith("  peers/nginx/objs/nginx")]
        self.enterContext(patch.object(switch.edge, "fingerprint", return_value=digest))
        self.send = self.enterContext(patch.object(signal, "pidfd_send_signal"))
        self.validate = self.enterContext(patch.object(subprocess, "run"))
        self.reply = self.enterContext(patch("builtins.print"))

    def test_validate_before_commit_and_no_replay(self):
        def validate(args, **kwargs):
            self.assertIn("-t", args)
            self.assertTrue(kwargs["check"])
            staged = Path(args[args.index("-c") + 1])
            self.assertEqual(staged.parent, self.root)
            self.assertEqual(staged.read_text(), switch.route(8080, 8101))
            self.assertEqual(self.config.read_text(), self.original)
            self.send.assert_not_called()

        self.validate.side_effect = validate
        switch.switch(*self.args)
        self.validate.assert_called_once()
        self.assertEqual(self.config.read_text(), switch.route(8080, 8101))
        with self.assertRaisesRegex(ValueError, "current route"):
            switch.switch(*self.args)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[1], signal.SIGHUP)
        self.reply.assert_called_once_with("signalled", flush=True)

    def test_invalid_stage_keeps_original(self):
        self.validate.side_effect = subprocess.CalledProcessError(1, "nginx")
        with self.assertRaises(subprocess.CalledProcessError):
            switch.switch(*self.args)
        self.assertEqual(self.config.read_text(), self.original)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["nginx.conf", "nginx.pid"])
        self.send.assert_not_called()
        self.reply.assert_not_called()

    def test_rc12_checks_both_nginx_pins_before_signalling(self):
        pins = []
        for revision in (switch.RC11, switch.RC12):
            path = self.root / revision[:8] / "interop/SHA256SUMS"
            path.parent.mkdir(parents=True)
            path.write_bytes((switch.driver.BASE / path.relative_to(self.root)).read_bytes())
            pins.append(path)
        with patch.object(switch.driver, "BASE", self.root):
            for path in pins:
                saved = path.read_bytes()
                path.write_bytes(b"")
                with self.assertRaisesRegex(ValueError, "wrong nginx"):
                    switch.switch(*self.args, rc12=True)
                self.send.assert_not_called()
                self.assertEqual(self.config.read_text(), self.original)
                path.write_bytes(saved)
            switch.switch(*self.args, rc12=True)
            self.send.assert_called_once()

    def test_failed_signal_never_retries_or_acknowledges(self):
        self.send.side_effect = ProcessLookupError
        with self.assertRaises(ProcessLookupError):
            switch.switch(*self.args)
        self.send.assert_called_once()
        self.reply.assert_not_called()

    def test_loss_after_signal(self):
        def kill(pid, sig):
            self.send.assert_called_once()
            self.assertEqual((pid, sig), (os.getpid(), signal.SIGKILL))
            raise SystemExit

        with patch.object(os, "kill", side_effect=kill), self.assertRaises(SystemExit):
            switch.switch(*self.args, lose_reply=True)
        self.reply.assert_not_called()


class HandoffTests(TestCase):
    def test_worker_and_reservation(self):
        from . import rollout

        times = {mark: i for i, mark in enumerate(rollout.MARKS, 1)}
        steps = [
            dict(times, helper_status=status, acknowledged=(status == 0),
                 helper_pid=pid, first_worker=index, held_after_switch=rollout.BUDGET - 2,
                 credit_queries=3)
            for index, (pid, status) in enumerate(((101, 0), (102, -signal.SIGKILL)))
        ]
        report = dict(switches=steps, senders=[101, 102])
        rollout.handoff(report)
        for key, value in (("first_worker", 2), ("first_worker", -1), ("first_worker", True),
                           ("held_after_switch", rollout.BUDGET - 1), ("credit_queries", 2)):
            with self.subTest(key=key, value=value), patch.dict(steps[1], {key: value}):
                with self.assertRaises(ValueError):
                    rollout.handoff(report)
