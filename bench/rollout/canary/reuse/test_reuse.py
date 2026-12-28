"""Check the recorder and challenge the pooled control with an always-close origin."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
from threading import Thread
import unittest
from unittest.mock import patch

from .. import trial
from . import run
from .record import Requests
from .run import pair, summarize

NGINX = os.environ.get("WIRELAB_NGINX") or shutil.which("nginx")


class RecordingTests(unittest.TestCase):
    def test_every_two_piece_split(self):
        for keepalive in (False, True):
            field = b"" if keepalive else b"Connection: close\r\n"
            request = b"GET / HTTP/1.1\r\nHost: wirelab.example\r\n" + field + b"\r\n"
            stream = request * (2 if keepalive else 1)
            for cut in range(len(stream) + 1):
                with self.subTest(keepalive=keepalive, cut=cut):
                    counter = Requests(keepalive)
                    counter.feed(stream[:cut])
                    counter.feed(stream[cut:])
                    self.assertEqual(counter.finish(), 2 if keepalive else 1)

    def test_partial_second_get_does_not_count_as_a_clean_first(self):
        counter = Requests(True)
        counter.feed(counter.expected + b"GET")
        with self.assertRaises(ValueError):
            counter.finish()

    def test_changed_request(self):
        counter = Requests(True)
        with self.assertRaises(ValueError):
            counter.feed(counter.expected.replace(b"GET", b"PUT"))

    def test_reconcile(self):
        for counts in ([], [1], [1, 1]):
            self.assertEqual(summarize(counts, len(counts))["outcome"], "inconclusive")
        self.assertEqual(summarize([3, 1, 2], 6),
                         dict(outcome="reused", first=3, subsequent=3, requests_per_socket=[1, 2, 3]))
        for counts in ([1], [2, 1], [0, 2]):
            with self.assertRaises(ValueError):
                summarize(counts, 2)
        with self.assertRaises(ValueError):
            summarize([1, 1], 2, control="keepalive")
        with self.assertRaises(ValueError):
            summarize([2], 2, control="close")


class Origin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.requests_here = []
        self.server.accepts.append(self.requests_here)

    def do_GET(self):
        self.requests_here.append(self.path)
        self.send_response(200)
        self.send_header("Content-Length", str(len(trial.BODY)))
        if self.server.always_close:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(trial.BODY)

    def log_message(self, *args):
        pass


@contextmanager
def example(always_close=False):
    with ThreadingHTTPServer((trial.HOST, 0), Origin) as server:
        server.always_close = always_close
        server.accepts = []
        thread = Thread(target=server.serve_forever, args=(.01,))
        thread.start()
        try:
            yield server.server_port, server.accepts
        finally:
            server.shutdown()
            thread.join()


@unittest.skipUnless(NGINX, "set WIRELAB_NGINX for the loopback controls")
class EdgeTests(unittest.TestCase):
    def test_relay_matches_actual_accepts(self):
        for pooled, expected in ((False, [["/"], ["/"]]), (True, [["/", "/"]])):
            with self.subTest(pooled=pooled), example() as (port, accepts):
                result = pair(Path(NGINX), port, keepalive=pooled)
                self.assertEqual(accepts, expected)
                self.assertEqual(result["requests_per_socket"], list(map(len, expected)))

    def test_exact_replies_without_reuse(self):
        with example(always_close=True) as (port, accepts):
            with self.assertRaisesRegex(ValueError, "two GETs on one origin"):
                pair(Path(NGINX), port, keepalive=True)
            self.assertEqual(accepts, [["/"], ["/"]])

    def test_edge_that_closes_after_each_get(self):
        text = run.keepalive_template()
        changed = text.replace("keepalive 1;", "keepalive 1; keepalive_requests 1;")
        self.assertNotEqual(changed, text)
        with patch.object(run, "keepalive_template", return_value=changed), example() as (port, accepts):
            with self.assertRaisesRegex(ValueError, "two GETs on one origin"):
                pair(Path(NGINX), port, keepalive=True)
            self.assertEqual(accepts, [["/"], ["/"]])


if __name__ == "__main__":
    unittest.main()
