"""Exercise the actual loopback bytes and the original busy-client accounting."""
from concurrent.futures import ThreadPoolExecutor
import socket
from unittest import TestCase
from unittest.mock import patch

from tests.library import busy_progress
from tests.library.idle_slots import BUSY_ROUNDS, GET
from tests.server.admission.drivers import event_loop

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\nHello World!"
WHOLE = [GET] * (BUSY_ROUNDS + 1)
# Require each prefix before we send the preceding reply, even if TCP splits the write.
SPLIT = [GET + b"G"] + [GET[1:] + b"G"] * (BUSY_ROUNDS - 1) + [GET[1:]]


class EventLoop(TestCase):
    def serve(self, peer, expected, bad_reply):
        with peer, peer.makefile("rb") as reader:
            peer.settimeout(5)
            fault_at = 0 if len(expected) == 1 else 1  # Waiter or first follow-up.
            for number, data in enumerate(expected):
                self.assertEqual(reader.read(len(data)), data)
                if bad_reply is not None and number == fault_at:
                    peer.sendall(bad_reply)
                    peer.shutdown(socket.SHUT_WR)
                    break
                peer.sendall(OK)
            self.assertEqual(reader.read(1), b"")  # No extra prefix or retry.

    def exercise(self, split, bad_reply=None, bad_waiter=None):
        trace = dict(split=split)
        data = SPLIT if split else WHOLE
        with socket.create_server(("127.0.0.1", 0)) as listener, ThreadPoolExecutor(4) as pool:
            listener.settimeout(5)
            run = pool.submit(event_loop.busy, listener.getsockname()[1], 2, trace=trace, split=split)
            workers, ports = [], []
            for requests, fault in ((data, bad_reply), (data, None), ([GET], bad_waiter)):
                peer, (_, port) = listener.accept()
                ports.append(port)
                workers.append(pool.submit(self.serve, peer, requests, fault))
            for worker in workers:
                worker.result()
            if bad_reply is None and bad_waiter is None:
                run.result()
            else:
                with self.assertRaises(AssertionError):
                    run.result()
            listener.setblocking(False)
            with self.assertRaises(BlockingIOError):
                listener.accept()

        self.assertEqual([p["port"] for p in trace["clients"]], ports[:2])
        self.assertEqual(trace["waiter"]["port"], ports[2])
        first, second = trace["clients"]
        self.assertLessEqual(first["replies"][0], second["sends"][0])
        self.assertLessEqual(second["replies"][0] + 200_000_000, trace["waiter"]["start"])
        with patch.object(busy_progress, "SLOTS", 2):
            counts, failures = busy_progress.summarize(trace)
        if bad_waiter is None:
            self.assertIsNotNone(counts["waiter_ms"])
        else:
            self.assertIsNone(counts["waiter_ms"])
            self.assertIn("AssertionError", counts["waiter_error"])
        if bad_reply is None:
            self.assertEqual(counts["replies"], 2 * len(WHOLE))
            self.assertEqual(failures, [])
        else:
            self.assertEqual(counts["replies"], 1 + len(WHOLE))
            self.assertEqual(counts["unattempted"], BUSY_ROUNDS - 1)
            self.assertEqual(failures, [trace["first"]])
            self.assertEqual((failures[0]["index"], failures[0]["number"]), (0, 1))
            self.assertIn("AssertionError" if bad_reply else "IncompleteReadError", failures[0]["error"])

    def test_whole(self):
        self.exercise(False)

    def test_split(self):
        self.exercise(True)

    def test_wrong_body(self):
        self.exercise(False, OK[:-1] + b"?")

    def test_eof(self):
        self.exercise(True, b"")

    def test_wrong_waiter_body(self):
        self.exercise(False, bad_waiter=OK[:-1] + b"?")
