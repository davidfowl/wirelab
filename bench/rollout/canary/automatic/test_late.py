"""An upstream reply can reach nginx after the observer snapshots its log."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import os
from pathlib import Path
import shutil
import socket
from threading import Event
import unittest

from .. import trial
from .loss import wait_for
from .observe import account
from .reconcile import reconcile


class LateCompletion(unittest.TestCase):
    def test_masked_failure(self):
        self.exercise(503, "failed", "fallback")

    def test_success(self):
        self.exercise(200, "sampled", "candidate")

    def exercise(self, status, outcome, route):
        nginx = os.environ.get("WIRELAB_NGINX") or shutil.which("nginx")
        self.assertTrue(nginx, "set WIRELAB_NGINX to an nginx executable")
        arrived, release = Event(), Event()
        listener = self.enterContext(socket.create_server((trial.HOST, 0)))
        listener.settimeout(2)

        def serve():
            for first in (True, False):
                with listener.accept()[0] as peer, peer.makefile("rb") as reader:
                    peer.settimeout(2)
                    self.assertEqual(reader.readline(), b"GET / HTTP/1.1\r\n")
                    while (field := reader.readline()) != b"\r\n":
                        self.assertTrue(field, "incomplete upstream request")
                    if not first:
                        arrived.set()
                        self.assertTrue(release.wait(2))
                    ok = first or status == 200
                    line = b"200 OK" if ok else b"503 Service Unavailable"
                    body = trial.BODY if ok else b"unavailable"
                    peer.sendall(b"HTTP/1.1 " + line + b"\r\nConnection: close\r\nContent-Length: "
                                 + str(len(body)).encode() + b"\r\n\r\n" + body)

        with trial.edge(Path(nginx), listener.getsockname()[1], all_requests=True) as (port, flag, log), \
                ThreadPoolExecutor(max_workers=1) as pool, \
                closing(HTTPConnection(trial.HOST, port, timeout=2)) as client:
            origin = pool.submit(serve)
            identity = log.stat()
            flag.touch(exist_ok=False)
            trial.request(port, trial.PATH)
            wait_for(lambda: log.read_bytes().count(b"\n") == 1, "first request missing")
            try:
                client.request("GET", trial.PATH)
                self.assertTrue(arrived.wait(2))
                flag.unlink()
                counts = dict(local=0, candidate=0, fallback=0)
                self.assertIsNone(account(log, identity, counts))
                self.assertEqual((counts["candidate"], counts["fallback"], counts["local"]), (1, 0, 0))
                result = dict(stop="deadline", outcome="sampled", checks=2, peak_ns=1, **counts)
            finally:
                release.set()
            origin.result(timeout=2)
            response = client.getresponse()
            self.assertEqual((response.status, response.read()), (200, trial.BODY))
            wait_for(lambda: log.read_bytes().count(b"\n") >= 2, "late request missing")
            rows = [line.split()[:4] for line in log.read_text().splitlines()]
            self.assertEqual(rows, [["candidate", "1", "200", "200"], [route, "1", str(status), "200"]])
            final = reconcile(flag.parent, result)
            self.assertEqual(final["outcome"], outcome)
            late = dict(local=0, candidate=0, fallback=0)
            late[route] = 1
            self.assertEqual(final["late"], late)
            self.assertEqual(final["total"], dict(late, candidate=late["candidate"] + 1))
