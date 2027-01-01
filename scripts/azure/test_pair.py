"""Offline transport checks. Both ends are local stubs using real pipes."""
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bench.soak.origin import split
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


class WitnessTests(unittest.TestCase):
    revision = "c" * 40

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.results = Path(tmp.name)
        self.child = None

    def wrapper(self, script, capture):
        popen = subprocess.Popen

        def launch(command, **kwargs):
            self.assertIsNone(self.child)
            driver = pair.driver_command(32123, self.revision, self.results)
            self.assertEqual(command[:3], ["/usr/bin/time", "-p", "-o"])
            self.assertEqual(command[3], str(self.results / "witness-ssh.time"))
            self.assertEqual(command[4:-2], driver[4:-4])
            self.assertNotIn("-R", command)
            self.assertEqual(command[-2], pair.DRIVER)
            self.assertIn(self.revision, command[-1])
            self.assertTrue(command[-1].endswith(
                "exec /usr/bin/time -p python3 -B -m bench.soak.origin.split.witness --respond"))
            self.assertTrue(kwargs["start_new_session"])
            stub = "import signal, sys; signal.alarm(5)\n" + script
            self.child = popen([sys.executable, "-c", stub], **kwargs)
            return self.child

        with patch.object(pair.subprocess, "Popen", side_effect=launch), \
             patch.object(split, "witness", SimpleNamespace(capture=capture), create=True), \
             patch.object(pair.sys, "stderr", io.StringIO()):
            return pair.main(["--witness", str(self.results), self.revision, "--stress"])

    def exchange(self, results, revision, reader, writer, command):
        self.assertEqual((results, revision), (self.results, self.revision))
        self.assertEqual(command, [sys.executable, "-B", "-m", "scripts.azure.pair",
                                   str(results), revision, "--stress"])
        (results / "witness.jsonl").write_bytes(b"stub")
        writer.write(b"stamp\n")
        writer.flush()
        self.assertEqual(reader.readline(), b"reply\n")
        return 3

    def test_original_stress_status_and_eof(self):
        script = """
assert input() == 'stamp'
print('reply', flush=True)
assert sys.stdin.read() == ''
print('clean EOF', file=sys.stderr)
"""
        self.assertEqual(self.wrapper(script, self.exchange), 3)
        self.assertEqual(self.child.returncode, 0)
        self.assertEqual((self.results / "witness.stderr").read_text(), "clean EOF\n")

    def test_responder_failure_overrides_pair(self):
        script = "assert input() == 'stamp'; print('reply', flush=True); raise SystemExit(255)"
        self.assertEqual(self.wrapper(script, self.exchange), 2)
        self.assertEqual(self.child.returncode, 255)
        self.assertEqual(json.loads((self.results / "witness-exit.json").read_bytes())["responder_exit"], 255)

    def test_timeout_reaps_group(self):
        script = "assert input() == 'stamp'; print('reply', flush=True); signal.pause()"
        with patch.object(pair, "RESPONDER_EXIT_SECONDS", .1), patch.object(os, "killpg", wraps=os.killpg) as kill:
            self.assertEqual(self.wrapper(script, self.exchange), 2)
            kill.assert_called_once_with(self.child.pid, signal.SIGKILL)
        self.assertEqual(self.child.returncode, -signal.SIGKILL)

    def test_capture_error_reaps_group(self):
        def failed(*args):
            raise ValueError("missing timestamp")

        with patch.object(os, "killpg", wraps=os.killpg) as kill:
            self.assertEqual(self.wrapper("signal.pause()", failed), 2)
            kill.assert_called_once_with(self.child.pid, signal.SIGKILL)
        self.assertEqual(self.child.returncode, -signal.SIGKILL)

    def test_broken_pipe_during_cleanup(self):
        def failed(results, revision, reader, writer, command):
            self.assertEqual(reader.readline(), b"closed\n")
            writer.write(b"pending")
            raise ValueError("no reader")

        script = "import os; os.close(0); print('closed', flush=True); signal.pause()"
        self.assertEqual(self.wrapper(script, failed), 2)
        self.assertEqual(self.child.returncode, -signal.SIGKILL)

    def test_real_witness_over_local_pipes(self):
        from bench.soak.origin.split import witness

        popen = subprocess.Popen

        def launch(command, **kwargs):
            if command[0] == "/usr/bin/time":
                return popen([sys.executable, "-B", "-m", witness.__name__, "--respond"], **kwargs)
            if Path(command[0]).name == "timedatectl":
                return popen(command, **kwargs)
            self.assertEqual(command[3:5], ["scripts.azure.pair", str(self.results)])
            return popen([sys.executable, "-c", "raise SystemExit(1)"], **kwargs)

        with patch.object(pair.subprocess, "Popen", side_effect=launch), \
             patch.object(witness.trial, "read_plan", return_value=({}, "a" * 64)):
            self.assertEqual(pair.main(["--witness", str(self.results), self.revision, "--stress"]), 1)
        rows = list(map(json.loads, (self.results / "witness.jsonl").read_bytes().splitlines()))
        receipt = rows.pop()
        self.assertGreaterEqual(len(rows), 2)
        self.assertEqual(receipt["pair_exit"], 1)
        self.assertEqual(receipt["count"], len(rows))
        self.assertLessEqual(rows[0][3], receipt["pair_start_ns"])
        self.assertLessEqual(receipt["pair_end_ns"], rows[-1][1])
        self.assertEqual(set(receipt["clocks"]), {"origin", "driver"})
        for role, first, last in (("origin", rows[0][1], rows[-1][3]),
                                  ("driver", rows[0][2], rows[-1][2])):
            before, after = receipt["clocks"][role]
            for phase, sample in (("before", before), ("after", after)):
                self.assertEqual((sample["role"], sample["phase"]), (role, phase))
                self.assertGreater(sample["resolution_ns"], 0)
                self.assertLessEqual(sample["monotonic_before_ns"], sample["monotonic_after_ns"])
            self.assertLessEqual(before["monotonic_after_ns"], first)
            self.assertLessEqual(last, after["monotonic_before_ns"])

    def test_bad_revision_never_launches(self):
        self.revision = "short"
        self.assertEqual(self.wrapper("", self.exchange), 2)
        self.assertIsNone(self.child)
