"""Check read-only, exact block reuse independently of the recorded timings."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import gzip
import http.client as http
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from tests.library import consumers
from . import header_memo as memo

HERE = Path(__file__).parent
A = [b"Content-Length: 12\r\n", b"\r\n"]
B = [A[0], b"Connection: close\r\n", A[1]]


class HeaderMemo(unittest.TestCase):
    def test_one_key_per_thread(self):
        reader = memo.Reader(True)

        def run():
            reader.local.port = 1
            start = len(reader.events)
            for lines in [A, A, B, A, [A[0], b"\n"], [b"Content-Length:\t12\r\n", A[1]]]:
                self.assertEqual(memo.fields(reader.parse(lines)), memo.fields(memo.PARSE(lines)))
            return [r[4] for r in reader.events[start:]]

        with ThreadPoolExecutor(1) as pool:
            self.assertEqual(run(), [False, True, False, False, False, False])
            reader.parse(A)
            self.assertEqual(pool.submit(run).result(), [False, True, False, False, False, False])
        reader.audit()
        reader.parse(A)["Connection"] = "close"
        with self.assertRaisesRegex(ValueError, "result differs"):
            reader.audit()

    def test_original_checks(self):
        reader = memo.Reader(True)
        reader.local.port = 1
        ok = b"HTTP/1.1 200 OK\r\n"
        header = b"".join(A)
        body = consumers.HELLO
        with patch.object(http, "_parse_header_lines", reader.parse):
            def reply(data):
                return consumers.response(BytesIO(data), 200, body)
            reply(ok + header + body)
            for data in (ok + header + body[:-1], ok + header + body[::-1],
                         b"HTTP/1.1 400 Bad\r\n" + header + body,
                         ok + header.replace(b"12", b"13") + body,
                         ok + A[0] + header + body,
                         ok + b"Transfer-Encoding: chunked\r\n" + header + body):
                with self.subTest(data=data), self.assertRaises(AssertionError):
                    reply(data)
            self.assertTrue(reader.events[1][4] and reader.events[2][4])
            with self.assertRaises(http.LineTooLong):
                reply(ok + b"X:" + b"a"*http._MAXLINE + b"\r\n" + header + body)
            self.assertEqual(reply(ok + b"".join(B) + body)["Connection"], "close")

    def test_record_controls(self):
        with gzip.open(HERE / "header-memo.jsonl.gz") as stream:
            src = next(line for line in stream if json.loads(line)["mode"] == "reuse")
        for index, value in ((0, 88), (1, 0), (2, -1), (3, True), (4, 0), (-1, -1)):
            row = json.loads(src)
            row["records"][0][index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                memo.paths(row)
        row = json.loads(src)
        row["records"].pop()
        with self.assertRaisesRegex(ValueError, "coverage"):
            memo.paths(row)
        row = json.loads(src)
        row["passed"] = not row["passed"]
        with self.assertRaisesRegex(ValueError, "deadline"):
            memo.paths(row)

    def test_grades_and_bounds(self):
        cases, expected = [], []
        passes = dict.fromkeys(memo.MODES, 0)
        hits = 0
        for reverse in (False, True):
            path = HERE / ("header-memo-reverse.jsonl.gz" if reverse else "header-memo.jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(memo.replay(path, reverse), 1)
            with gzip.open(path) as stream:
                for row in map(json.loads, stream):
                    passes[row["mode"]] += row["passed"]
                    _, samples, count = memo.paths(row)
                    hits += count
                    if samples:
                        cases.append("/".join(",".join(map(str, s)) for s in samples))
                        a = min(t-w for t, e, w, _ in samples)
                        b = min(t-e+w for t, e, w, _ in samples)
                        expected.append(f"{a >= 10**9} {b >= 10**9}".lower())
        self.assertEqual(passes, {"plain": 6, "timed": 6, "reuse": 10})
        self.assertEqual(hits, 3700)
        self.assertEqual(expected.count("true false"), 7)
        self.assertEqual(expected.count("false false"), 17)
        out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "HeaderMemo.lean",
                                       *cases], text=True)
        self.assertEqual(out.splitlines(), expected)
