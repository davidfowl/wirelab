"""Offline transport checks. Both ends are local stubs using real pipes."""
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import pair


class PairTests(unittest.TestCase):
    def test_endpoint(self):
        for bad in (0, 80, 65536, True, 32768.5, "32768", None):
            with self.subTest(port=bad), self.assertRaises(ValueError):
                line = json.dumps({"nginx_loopback_port": bad}).encode()
                pair.endpoint(io.BytesIO(line), io.BytesIO())

    def test_pair(self):
        # The SSH stub must receive the response, then the host needs EOF.
        host = """
import sys
print('startup', file=sys.stderr)
print('{"nginx_loopback_port": 32123}', file=sys.stderr, flush=True)
assert input() == 'ping'
print('reply', flush=True)
assert sys.stdin.read() == ''
print('done', file=sys.stderr)
"""
        driver = """
import sys
print('driver', file=sys.stderr)
print('ping', flush=True)
assert input() == 'reply'
"""
        popen = subprocess.Popen
        revision = "c" * 40
        for live, ssh, expected in ((0, 0, 0), (1, 0, 1), (2, 0, 2), (3, 0, 3), (0, 255, 2)):
            def launch(command, **kwargs):
                if command[0] == "prlimit":
                    self.assertIn("--nofile=512:512", command)
                    self.assertIn("bench.soak.origin.split.host", command)
                    script, code = host, live
                else:
                    self.assertIn("StrictHostKeyChecking=yes", command)
                    self.assertIn("ExitOnForwardFailure=yes", command)
                    self.assertIn("BatchMode=yes", command)
                    self.assertEqual(command[-4:-1], ["-R", "127.0.0.1:32123:127.0.0.1:32123", pair.DRIVER])
                    self.assertIn(revision, command[-1])
                    self.assertTrue(command[-1].endswith("bench.soak.origin.split.driver 32123"))
                    script, code = driver, ssh
                stub = "import signal; signal.alarm(5)\n" + script + f"raise SystemExit({code})"
                return popen([sys.executable, "-c", stub], **kwargs)

            with self.subTest(live=live, ssh=ssh), TemporaryDirectory() as tmp, \
                 patch.object(pair.subprocess, "Popen", side_effect=launch):
                path = Path(tmp)
                self.assertEqual(pair.run(path, revision, ["--stress"]), expected)
                self.assertIn("done", (path / "host.stderr").read_text())
                self.assertEqual((path / "driver.stderr").read_text(), "driver\n")
                report = json.loads((path / "transport.json").read_text())
                self.assertEqual((report["host_exit"], report["driver_exit"]), (live, ssh))

    def test_failed_host_never_starts_ssh(self):
        with TemporaryDirectory() as tmp:
            stub = subprocess.Popen([sys.executable, "-c", "import sys; print('failed', file=sys.stderr)"],
                                    stderr=subprocess.PIPE)
            with patch.object(pair.subprocess, "Popen", return_value=stub) as launch:
                self.assertEqual(pair.run(Path(tmp), "c" * 40, []), 2)
                launch.assert_called_once()
                self.assertEqual((Path(tmp) / "host.stderr").read_text(), "failed\n")
