import io
import json
import lzma
from pathlib import Path
import unittest

from .report import analyze, p99, read, split
from .run import COUNT, LANES, order, verify


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with lzma.open(Path(__file__).with_name("runs.jsonl.xz"), "rt") as stream:
            cls.lines = stream.readlines()

    def test_capture(self):
        rows = read(self.lines)
        self.assertEqual(list(order()), [(r["round"], r["mode"]) for r in rows])
        self.assertEqual(437, sum(b["timely"] for r in rows if r["mode"] == "sync"
                                  for b in r["batches"][:4]))

    def test_incomplete_or_reordered(self):
        for lines in (self.lines[1:], self.lines[:-1], self.lines[::-1], self.lines * 2):
            with self.assertRaises(ValueError):
                read(lines)

    def test_invalid_counters(self):
        for name, value in (("elapsed_ns", 1), ("allocated", False), ("cpu_ns", 0),
                            ("rss_peak", 1), ("workers", -1)):
            row = json.loads(self.lines[0])
            row[name] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                read([json.dumps(row), *self.lines[1:]])

    def test_backlog_is_not_dispatch_delay(self):
        stamps = [(i * 10, i * 10 + 1) for i in range(COUNT)]
        due = LANES * 10
        stamps[0] = (0, due + 7)
        stamps[LANES] = (due + 9, due + 12)
        parts = list(split(stamps, COUNT * 10))
        self.assertEqual((7, 2, 3, 12), parts[LANES])
        self.assertEqual((0, 0, 1, 1), parts[1])
        stamps[LANES] = (due + 6, due + 12)
        with self.assertRaises(ValueError):
            list(split(stamps, COUNT * 10))

    def test_window_and_release(self):
        b = json.loads(self.lines[0])["batches"][0]
        deadline = 500_000_000
        b["release_ns"] = deadline + 2
        b["stamps"] = [(i * deadline // COUNT, i * deadline // COUNT + 1) for i in range(COUNT)]
        for i in range(3):
            b["stamps"][i - 3] = [deadline - 1, deadline + i]
        result = analyze(b, 500)
        self.assertEqual(COUNT - 2, result["timely"])
        self.assertEqual(COUNT - 1, result["verified_before"])
        b["release_ns"] = deadline - 1
        with self.assertRaises(ValueError):
            analyze(b, 500)

    def test_one_stalled_lane(self):
        b = json.loads(self.lines[0])["batches"][0]
        deadline = 500_000_000
        b["stamps"] = [(i * deadline // COUNT, i * deadline // COUNT + 1) for i in range(COUNT)]
        b["stamps"][0] = (0, deadline + 1)
        for i in range(LANES, COUNT, LANES):
            b["stamps"][i] = (deadline + i, deadline + i + 1)
        b["stamps"][-1] = (deadline + 1, deadline + 2)
        result = analyze(b, 500)
        self.assertEqual((15, 1, 1), (result["queued"], result["unsent"], result["pending"]))
        self.assertEqual(COUNT - 17, result["timely"])

    def test_rank(self):
        self.assertEqual(254, p99(range(1, 257)))


class Replies(unittest.TestCase):
    class Stream(io.BytesIO):
        def recv(self, size):
            return self.read(min(size, 3))

    def test_split_reply_and_eof(self):
        head = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2\r\n\r\n"
        verify(self.Stream(head + b"ok"), b"ok", True)
        for data in (head, head + b"o", head + b"ox", head + b"okx",
                     head.replace(b"200", b"503") + b"ok"):
            with self.assertRaises(ValueError):
                verify(self.Stream(data), b"ok", True)
