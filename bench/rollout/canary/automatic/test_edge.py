"""One sampled nginx edge, two existing client connections and a masked 503."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
from threading import Event, Thread
import time
import unittest

from ..trial import BODY, HOST, PATH, edge
from .watch import watch


class AutomaticRollback(unittest.TestCase):
    def test_fallback_while_another_get_is_running(self):
        nginx = os.environ.get("WIRELAB_NGINX") or shutil.which("nginx")
        self.assertTrue(nginx, "set WIRELAB_NGINX to an nginx executable")
        arrived, release = Event(), Event()
        forwarded = []

        class Origin(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                forwarded.append(self.requestline)
                if len(forwarded) == 1:
                    arrived.set()
                    if not release.wait(.2):  # Stay inside the template’s 250 ms read timeout.
                        return
                    self.send_response(200)
                    self.send_header("X-Recorder", "held")
                    body = BODY
                else:
                    self.send_response(503)
                    body = b"unavailable"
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

        def reply(client, marker=None):
            response = client.getresponse()
            self.assertEqual((response.status, response.read(), response.getheader("X-Recorder")),
                             (200, BODY, marker))

        with edge(Path(nginx), server.server_port, all_requests=True) as (port, flag, log), \
                ThreadPoolExecutor(max_workers=1) as pool, \
                closing(HTTPConnection(HOST, port, timeout=2)) as first, \
                closing(HTTPConnection(HOST, port, timeout=2)) as second:
            monitor = pool.submit(watch, flag.parent, window=2)
            until = time.monotonic() + 1
            while not flag.exists() and not monitor.done() and time.monotonic() < until:
                time.sleep(.002)
            self.assertTrue(flag.exists(), "monitor did not arm")
            first.connect()
            second.connect()
            original = second.sock
            try:
                first.request("GET", PATH)
                self.assertTrue(arrived.wait(1))
                second.request("GET", PATH)
                reply(second)
                self.assertEqual(monitor.result(timeout=.15), "fallback")
                self.assertFalse(flag.exists())
                second.request("GET", PATH)
                reply(second)
                self.assertIs(second.sock, original)
                self.assertEqual(forwarded, ["GET / HTTP/1.1"] * 2)
            finally:
                release.set()
            reply(first, "held")
            until = time.monotonic() + 1
            while len(log.read_text().splitlines()) < 3 and time.monotonic() < until:
                time.sleep(.002)
            rows = [line.split() for line in log.read_text().splitlines()]
            # A monitor that only sees downstream statuses misses the failure.
            self.assertFalse(any(row[3] != "200" for row in rows))
            self.assertEqual([row[:4] for row in rows], [
                ["fallback", "1", "503", "200"],
                ["local", "1", "-", "200"],
                ["candidate", "1", "200", "200"],
            ])
