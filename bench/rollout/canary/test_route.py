from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
import shutil
from pathlib import Path
from threading import Thread
import unittest

from .trial import edge, summarize


class RouteTests(unittest.TestCase):
    def test_fixed_get_and_fallback(self):
        requests = []

        class Origin(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                requests.append((self.requestline, sorted(self.headers.items())))
                ok = len(requests) == 1
                body = b"Hello World!" if ok else b"unavailable"
                self.send_response(200 if ok else 503)
                self.send_header("Content-Length", str(len(body)))
                if ok:
                    self.send_header("X-Recorder", "origin")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = self.enterContext(HTTPServer(("127.0.0.1", 0), Origin))
        worker = Thread(target=server.serve_forever, args=(0.02,))
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

        path = os.environ.get("WIRELAB_NGINX") or shutil.which("nginx")
        self.assertTrue(path, "set WIRELAB_NGINX to an nginx executable")
        with edge(Path(path), server.server_port, all_requests=True) as (port, flag, _):
            client = HTTPConnection("127.0.0.1", port, timeout=3)
            self.addCleanup(client.close)
            client.connect()
            original = client.sock
            for step, marker in enumerate((None, "origin", None, None)):
                if step == 1:
                    flag.touch()
                if step == 3:
                    flag.unlink()
                client.request("GET", "/wirelab/hello", headers={"User-Agent": "test", "X-Dummy": "sample"})
                reply = client.getresponse()
                self.assertEqual((reply.status, reply.read(), reply.getheader("X-Recorder")),
                                 (200, b"Hello World!", marker))
                self.assertIs(client.sock, original)
            client.close()
        expected = ("GET / HTTP/1.1", [("Connection", "close"), ("Host", "wirelab.example")])
        self.assertEqual(requests, [expected, expected])

    def test_rollback_must_stop_attempts_even_when_clients_get_200(self):
        rows = ["local 0 - 200 12 0.000 -", "fallback 1 502 200 12 0.001 0.001"]
        self.assertEqual(summarize("down", rows, [1000, 2000])["upstream"]["502"], 1)
        with self.assertRaisesRegex(ValueError, "route"):
            summarize("rollback", rows, [1000, 2000])
        with self.assertRaises(ValueError):
            summarize("down", rows, [1000])
