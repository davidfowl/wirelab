"""Direct origin checks are separate from the edge's sampled requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
import unittest
from unittest.mock import patch

from ..trial import BODY, HOST
from .observe import Probe, observe
from .test_watch import CANDIDATE, LOCAL

WRONG = b"Hello World?"
FALLBACK = "fallback 1 503 200 12 0.001 0.001\n"


class Observations(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.flag = self.root / "enabled"
        self.log = self.root / "attempts.log"
        self.log.touch()

    def exercise(self, stop, outcome="failed", *, before=BODY, after=BODY,
                 delayed=False, lines="", counts=(0, 0, 0)):
        calls = []
        release = Event()
        flag, log = self.flag, self.log

        class Origin(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                active = flag.exists()
                calls.append((active, self.requestline, self.headers.get("Host")))
                if active and len(calls) == 2 and lines:
                    with log.open("a") as stream:
                        stream.write(lines)
                body = after if active else before
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                # A fast status line alone cannot satisfy the body deadline.
                if active and delayed:
                    release.wait(1)
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        server = self.enterContext(ThreadingHTTPServer((HOST, 0), Origin))
        worker = Thread(target=server.serve_forever, args=(.01,))
        worker.start()
        self.addCleanup(worker.join, 1)
        self.addCleanup(server.shutdown)
        launches = []
        start = Probe.start

        def record(probe):
            launches.append(flag.exists())
            start(probe)

        try:
            with patch.object(Probe, "start", record):
                result = observe(self.root, origin=server.server_port, window=.5,
                                 interval=.15, budget=.1)
        finally:
            release.set()
        self.assertFalse(flag.exists())
        self.assertEqual((result["stop"], result["outcome"]), (stop, outcome))
        self.assertEqual(tuple(result[k] for k in ("candidate", "fallback", "local")), counts)
        self.assertEqual(launches, [False] + [True] * (len(calls) - 1))
        arrivals = [active for active, *_ in calls]
        # Only the last follow-up can straddle expiry. An earlier follow-up
        # must already have reached the origin with sampling enabled.
        if stop == "deadline" and len(calls) >= 3 and not arrivals[-1]:
            self.assertEqual(arrivals[:-1], launches[:-1])
        else:
            self.assertEqual(arrivals, launches)
        for _, request, host in calls:
            self.assertEqual((request, host), ("GET / HTTP/1.1", "wirelab.example"))
        if before != BODY:
            self.assertEqual((len(calls), result["checks"]), (1, 0))
        elif stop in ("wrong-response", "slow"):
            self.assertEqual((len(calls), result["checks"]), (2, 1))
        elif stop == "deadline":
            self.assertEqual(result["checks"], len(calls))
            self.assertGreater(result["checks"], 1)
            self.assertGreater(result["peak_ns"], 0)

    def test_probe_in_flight_when_sampling_ends(self):
        # Give the observer one edge candidate and one completed follow-up.
        # The final direct GET starts while armed and returns after disarm.
        for failure in (None, "wrong-response"):
            with self.subTest(failure=failure):
                self.log.write_text("")
                arrived, release = Event(), Event()
                phases = []

                def direct(origin, budget):
                    phases.append(self.flag.exists())
                    if len(phases) == 3:
                        arrived.set()
                        if not release.wait(2):
                            raise AssertionError("probe was not released")
                        return failure

                def window(directory, *, window, cancelled):
                    self.flag.touch()
                    try:
                        self.log.write_text(CANDIDATE)
                        self.assertFalse(cancelled())
                        until = monotonic() + 2
                        while not arrived.is_set() and monotonic() < until:
                            self.assertFalse(cancelled())
                            arrived.wait(.001)
                        self.assertTrue(arrived.is_set())
                    finally:
                        self.flag.unlink()
                        release.set()
                    return "deadline"

                with patch(__package__ + ".observe.watch", window), patch(__package__ + ".observe.request", direct):
                    result = observe(self.root, origin=1, window=2, interval=.001, budget=1)
                self.assertFalse(self.flag.exists())
                self.assertEqual(phases, [False, True, True])
                self.assertEqual(result["candidate"], 1)
                self.assertEqual(result["checks"], 2 if failure else 3)
                self.assertEqual(result["stop"], failure or "deadline")
                self.assertEqual(result["outcome"], "failed" if failure else "sampled")

    def test_failed_preflight_never_arms(self):
        self.exercise("wrong-response", before=WRONG)

    def test_unavailable_preflight(self):
        with socket.socket() as offline:
            offline.bind((HOST, 0))  # Reserve the port without listening.
            result = observe(self.root, origin=offline.getsockname()[1], window=.5,
                             interval=.15, budget=.1)
        self.assertFalse(self.flag.exists())
        self.assertEqual((result["stop"], result["outcome"]), ("unavailable", "failed"))
        for key in ("candidate", "fallback", "local", "checks"):
            self.assertEqual(result[key], 0)

    def test_same_size_body_disarms(self):
        self.exercise("wrong-response", after=WRONG)

    def test_slow_body_disarms(self):
        self.exercise("slow", delayed=True)

    def test_direct_checks_do_not_count_as_samples(self):
        self.exercise("deadline", "inconclusive", lines=LOCAL, counts=(0, 0, 1))

    def test_sampled(self):
        self.exercise("deadline", "sampled", lines=LOCAL + CANDIDATE, counts=(1, 0, 1))

    def test_masked_failure_disarms_despite_healthy_origin(self):
        self.exercise("fallback", lines=LOCAL + CANDIDATE + FALLBACK, counts=(1, 1, 1))

    def test_cancelled_before_preflight(self):
        result = observe(self.root, origin=1, window=.5, interval=.15, budget=.1, cancelled=lambda: True)
        self.assertEqual((result["stop"], result["outcome"], result["checks"]), ("manual", "inconclusive", 0))
        self.assertFalse(self.flag.exists())

    def test_existing_owner(self):
        self.flag.write_text("other")
        with self.assertRaises(ValueError):
            observe(self.root, origin=1, window=.5, interval=.15, budget=.1)
        self.assertEqual(self.flag.read_text(), "other")

    def test_requires_opt_in(self):
        import subprocess
        import sys

        command = [sys.executable, "-B", "-m", __package__ + ".observe", self.root,
                   "--origin", "1", "--window", ".5", "--interval", ".15", "--budget-ms", "100"]
        refused = subprocess.run(command, capture_output=True)
        self.assertEqual(refused.returncode, 2)
        self.assertIn(b"--arm", refused.stderr)
        self.assertFalse(self.flag.exists())

    def test_cli_disarms_nginx_while_origin_stays_up(self):
        import json
        import os
        import shutil
        import subprocess
        import sys
        from contextlib import closing
        from http.client import HTTPConnection
        from ..trial import edge
        from .loss import wait_for
        from .run import persistent

        nginx = os.environ.get("WIRELAB_NGINX") or shutil.which("nginx")
        self.assertTrue(nginx, "set WIRELAB_NGINX to an nginx executable")
        changed = Event()

        class Origin(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                body = WRONG if changed.is_set() else BODY
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = self.enterContext(ThreadingHTTPServer((HOST, 0), Origin))
        worker = Thread(target=server.serve_forever, args=(.01,))
        worker.start()
        self.addCleanup(worker.join, 1)
        self.addCleanup(server.shutdown)
        with edge(Path(nginx), server.server_port, all_requests=True) as (port, flag, log), \
                closing(HTTPConnection(HOST, port, timeout=2)) as peer:
            command = [sys.executable, "-B", "-m", __package__ + ".observe", flag.parent, "--arm",
                       "--origin", str(server.server_port), "--window", "5", "--interval", ".05",
                       "--budget-ms", "500"]
            with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
                try:
                    wait_for(flag.exists, "monitor never armed")
                    peer.connect()
                    original = peer.sock
                    persistent(peer, original)
                    changed.set()
                    result = json.loads(process.communicate(timeout=3)[0])
                    self.assertEqual(process.returncode, 1)
                    self.assertEqual((result["stop"], result["candidate"]), ("wrong-response", 1))
                    self.assertFalse(flag.exists())
                    persistent(peer, original)
                    wait_for(lambda: log.read_bytes().count(b"\n") >= 2, "missing access rows")
                    self.assertEqual([r.split()[0] for r in log.read_text().splitlines()], ["candidate", "local"])
                finally:
                    if process.poll() is None:
                        process.terminate()
