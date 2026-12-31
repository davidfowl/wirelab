"""Offline controls for archived server pairings through nginx."""
from contextlib import nullcontext
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import echo


class Echo(TestCase):
    def setUp(self):
        self.expected = dict(revision="a" * 40, archives={"blood": "b" * 64}, nginx={"binary": "c" * 64})
        rows = []
        for case in echo.matrix():
            profile = case["profile"]
            steps = [echo.STREAM] if profile == "stream" else list(echo.buffered.EXPECTED[profile])
            row = dict(case, steps=steps, status="passed")
            if case["route"] == "nginx":
                port = echo.clients.EXAMPLES[case["server"]][1]
                row["log"] = "".join(f"7 {i} {method} {path} 127.0.0.1:{port} {status} {status}\n"
                                     for i, (method, path, status, _) in enumerate(
                                         (r.split() for r in echo.REQUESTS[profile]), 1))
            rows.append(row)
        self.report = dict(self.expected, harness="d" * 40, results=rows, filesCheckedAfter=True)
        self.assertEqual(len(rows), 21)
        self.assertEqual(len({(r["server"], r["client"]) for r in rows if r["profile"] == "stream"}), 9)
        echo.validate(self.report, self.expected)

    def test_failed_or_different_run(self):
        for changes in (dict(filesCheckedAfter=False), dict(archives={}), dict(nginx={}),
                        dict(results=self.report["results"][:-1])):
            with self.assertRaises(ValueError):
                echo.validate(self.report | changes, self.expected)
        for index, changes in [(0, dict(client="blood")), (1, dict(steps=[])), (2, dict(status="failed")),
                               (3, dict(steps=["get"])), (6, dict(steps=["echo", "reused", "eof"]))]:
            report = deepcopy(self.report)
            report["results"][index].update(changes)
            with self.assertRaises(ValueError):
                echo.validate(report, self.expected)

    def test_log_must_match_each_exchange(self):
        for before, after in [("7 5 GET", "8 5 GET"), ("7 4 POST", "7 4 GET"), ("7 2 POST", "7 1 POST"),
                              ("18096", "18097"), ("200 200", "502 200"), ("200 200", "200 502")]:
            report = deepcopy(self.report)
            row = report["results"][0]
            row["log"] = row["log"].replace(before, after, 1)
            with self.subTest(after=after), self.assertRaises(ValueError):
                echo.validate(report, self.expected)

    def test_good_access_log_cannot_hide_failed_body(self):
        row = self.report["results"][0]
        with (patch.object(echo, "server", return_value=nullcontext()),
              patch.object(echo.proxy, "logged_edge", return_value=nullcontext(9000)),
              patch.object(echo.clients, "stream_echo", side_effect=AssertionError)):
            echo.exchange(row, next(echo.matrix()), "nginx")
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["steps"], [])
        self.assertTrue(row["log"])
        with self.assertRaises(ValueError):
            echo.validate(self.report, self.expected)
