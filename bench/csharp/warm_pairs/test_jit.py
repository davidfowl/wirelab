from contextlib import redirect_stdout
from io import BytesIO, StringIO
import os
import unittest
from unittest.mock import Mock, patch

from . import jit


def records():
    ids = dict.fromkeys((*jit.FILES, "client", "hook"), "f" * 64)
    rows = []
    for i, job in enumerate(jit.schedule()):
        go = dict(before=2, after=3, methods=42, il=600, ticks=12000, local=1)
        done = dict(go, before=800_000_010, after=800_000_020, methods=44, il=664, ticks=32000)
        control = dict(before=800_000_030, after=800_000_040, methods=45, il=684, ticks=35000, local=2)
        rows.append(dict(ids=ids.copy(), job=job, requests=40_000, dials=5, wall_ns=800_000_000 + i,
                         server_ns=600_000_000, p50_us=60.1, p99_us=98.3, go=go, done=done, control=control))
    return rows


class DiagnosticTests(unittest.TestCase):
    def test_schedule_and_units(self):
        rows = records()
        self.assertEqual([200, 500, 500, 200, 200, 500], [r["job"]["warm"] // 1000 for r in rows])
        with redirect_stdout(StringIO()) as log:
            jit.replay(rows)
        self.assertEqual(log.getvalue().splitlines()[1], "0 200000 2 64 2.0 0 15.0 5")

    def test_reject_bad_records(self):
        for path, value in [(("job", "warm"), 200000), (("job", "senders"), 1),
                            (("ids", "hook"), "a" * 64), (("requests",), 39999),
                            (("p99_us",), float("nan")), (("done", "ticks"), 1000),
                            (("wall_ns",), 900_000_000), (("control", "local"), 1),
                            (("control", "il"), 664), (("control", "methods"), 44)]:
            with self.subTest(path=path):
                rows = records()
                field = rows[2]
                for key in path[:-1]:
                    field = field[key]
                field[path[-1]] = value
                with self.assertRaises(ValueError):
                    jit.replay(rows)

    def test_missing_or_duplicate_launch(self):
        rows = records()
        with self.assertRaises(ValueError):
            jit.replay(rows[:-1])
        rows[5] = dict(rows[1], job=rows[5]["job"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            jit.replay(rows)

    def test_incomplete_client_output_is_bounded(self):
        r, w = os.pipe()
        with os.fdopen(r, "rb") as reader, os.fdopen(w, "wb", buffering=0) as writer:
            os.set_blocking(r, False)
            with self.assertRaises(TimeoutError):
                jit.line(reader, 0)
            writer.write(b"ready")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                jit.line(reader, 0)

    def test_failed_probe_stops_client(self):
        client = Mock(stdin=BytesIO(), stdout=Mock())
        client.poll.return_value = None
        with patch.object(jit.os, "set_blocking"), patch.object(jit, "line", return_value=b"ready\n"):
            with self.assertRaises(TimeoutError):
                jit.measure(client, Mock(), Mock(side_effect=TimeoutError))
        client.kill.assert_called_once()
        client.wait.assert_called_once()
