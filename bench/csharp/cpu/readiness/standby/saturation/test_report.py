import io
import json
import lzma
from pathlib import Path
import unittest

from .report import check, read
from .run import COUNT, LANES, RENEW, ROUNDS, WINDOW_NS, busy, verify


class Traffic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with lzma.open(Path(__file__).with_name("runs.jsonl.xz"), "rt") as stream:
            cls.lines = stream.readlines()

    def test_capture(self):
        rows = list(read(self.lines))
        self.assertEqual(4 * ROUNDS * COUNT, sum(len(b["stamps"]) for r in rows for b in r["batches"]))

    def test_alternation_and_reuse_budget(self):
        self.assertLessEqual(1 + RENEW * (COUNT // LANES), 100)
        self.assertLessEqual(1 + ROUNDS, 100)
        for turn in range(1, ROUNDS + 1):
            for lane in range(LANES):
                calls = [busy(i, turn) for i in range(lane, COUNT, LANES)]
                self.assertEqual(8, sum(calls))
                self.assertTrue(all(a != b for a, b in zip(calls, calls[1:])))

    def test_capacity_and_drain(self):
        for field in ("started", "drain", "cpu"):
            b = json.loads(self.lines[0])["batches"][0]
            if field == "started":
                b["sample"][field] -= 1
            else:
                b[field] = 1 if field == "drain" else 0
            with self.subTest(field=field), self.assertRaises(ValueError):
                check(b)

    def test_late_ping_is_counted_before_release(self):
        b = json.loads(self.lines[0])["batches"][0]
        last = max(t for _, t in b["stamps"])
        b["stamps"][-1][1] = max(last, WINDOW_NS) + 2
        b["release"] = b["stamps"][-1][1] + 1
        self.assertLess(check(b)["timely"], COUNT)
        b["release"] -= 2
        with self.assertRaisesRegex(ValueError, "premature"):
            check(b)

    def test_missing_or_misordered(self):
        for lines in (self.lines[:-1], self.lines[1:], self.lines * 2):
            with self.assertRaises(ValueError):
                list(read(lines))


class Stream(io.BytesIO):
    def recv(self, size):
        return self.read(min(3, size))


class Replies(unittest.TestCase):
    def test_busy_body_and_status(self):
        reply = b"HTTP/1.1 503 \r\nContent-Length: 4\r\n\r\nbusy"
        verify(Stream(reply), 503, b"busy", False)
        for data in (reply[:-1], reply.replace(b"503", b"200"), reply.replace(b"busy", b"done")):
            with self.assertRaises(ValueError):
                verify(Stream(data), 503, b"busy", False)

    def test_release_has_no_content_length(self):
        head = b"HTTP/1.1 204 \r\nConnection: close\r\n"
        verify(Stream(head + b"\r\n"), 204, b"", True)
        for extra in (b"Content-Length: 0\r\n\r\n", b"\r\nx"):
            with self.assertRaises(ValueError):
                verify(Stream(head + extra), 204, b"", True)
