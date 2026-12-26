"""Exercise the original exchange and response checks without opening a socket."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from .... import placement
from . import capture

OK = placement.HEAD + b"Tue, 15 Nov 1994 08:12:31 GMT" + placement.END


class Reader(TestCase):
    def launch(self, queued, wire=OK, tail=b""):
        events = dict(start=100, offered=60, setup=101, pool=102, publish=103,
                      published=104, attempt=105, accepted=106, session=107,
                      first=108, front=108, write=109, written=150, last=108,
                      returned=111, done=190, joined=200)
        child = SimpleNamespace(pid=1, stdin=StringIO(),
                                stdout=StringIO("1234\n" + json.dumps(events) + "\n"))
        trace = []
        clock = iter([65, 70, 80, 90, 120, 121, 125] + [155] * (queued - 1) + [180])
        stats = iter([b"100 10 1\n", b"250 33 4\n"])

        def now():
            stamp = next(clock)
            trace.append(stamp)
            return stamp

        def stat():
            trace.append("stat")
            return next(stats)

        def recv(n, flags=None):
            if n == 1:
                return tail
            self.assertEqual((n, flags), (placement.SIZE, placement.socket.MSG_WAITALL))
            trace.append("recv")
            return wire

        peer = SimpleNamespace(sendall=lambda _: None, recv=recv,
                               shutdown=lambda _: trace.append("shutdown"))
        with (capture.instrument(),
              patch.object(capture, "monotonic_ns", now),
              patch.object(capture, "STAT", SimpleNamespace(read_bytes=stat)),
              patch.object(placement.os, "sched_getaffinity", return_value={0, 1}),
              patch.object(placement.socket, "create_connection", return_value=nullcontext(peer))):
            sample = placement.exchange(child, "first", queued, True)
        self.assertEqual(child.stdin.getvalue(), "armed\ndone\n")
        self.assertEqual(trace[:10], [65, "stat", 70, 80, 90, "recv", 120, 121, "stat", 125])
        self.assertEqual(trace[10], "shutdown" if queued == 1 else "recv")
        return sample

    def test_brackets(self):
        for queued in (1, 128):
            with self.subTest(queued=queued):
                sample = self.launch(queued)
                t = placement.sample("first", queued, sample, True)
                self.assertEqual([t[k] for k in ("armed", "receive", "reply", "sent")],
                                 [-20, -10, 20, 80])
                # Deliberately oversized CPU delta must survive capture.
                self.assertEqual(sample.clock, [[-35, -30, 100, 10, 1], [21, 25, 250, 33, 4]])

    def test_original_wire_checks(self):
        for wire, tail in ((OK[:-1], b""), (OK.replace(b"Tue", b"Wed"), b""), (OK, b"x")):
            with self.subTest(wire=wire, tail=tail), self.assertRaises(ValueError):
                self.launch(1, wire, tail)

    def test_measured_rows_only(self):
        self.assertEqual(len(capture.ORDER), 36)
        # Run measure's real loops and encoder, replacing its child and
        # exchanges with numbered samples. Every queue has its own warmups.
        child = SimpleNamespace(stdin=None, stdout=StringIO('{"queued":1}\n{"queued":128}\n'),
                                wait=lambda timeout: 0, poll=lambda: 0)
        output = StringIO()
        count = placement.CYCLES + placement.WARMUPS
        samples = [capture.Sample([i], 0, [(i, i, i, i, i)]) for i in range(2 * count)]
        with (capture.instrument(), redirect_stdout(output),
              patch.object(placement, "exchange", side_effect=samples),
              patch.object(placement.os, "sched_setaffinity"),
              patch.object(placement.os, "sched_getaffinity", return_value={0, 1}),
              patch.object(placement.subprocess, "Popen", return_value=nullcontext(child))):
            placement.measure("unused", 0, "first", "overlap", True)
        rows = list(map(json.loads, output.getvalue().splitlines()))
        self.assertEqual([row["queued"] for row in rows], [1, 128])
        for index, row in enumerate(rows):
            measured = samples[index * count + placement.WARMUPS:(index + 1) * count]
            self.assertEqual(row["samples"], [list(s) for s in measured])
            self.assertEqual(row["readerClock"], [s.clock for s in measured])
