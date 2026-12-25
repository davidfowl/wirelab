"""Controls for the workload's wire checks and recorded process counters."""
import contextlib
import csv
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from bench.csharp.dispatch import report as dispatch_report
from bench.csharp.writer_cost.report import report
from bench.library import date, exchange, LINKS
from bench.pressure import report as pressure_report
from bench.report import allocations, summarize, writers


class LibraryBench(unittest.TestCase):
    @patch("bench.library.time.time", return_value=100)
    def test_response(self, _clock):
        head = (b"HTTP/1.1 200 OK\r\nDate: " + date(100) + b"\r\nContent-Length: 3\r\n"
                b"X-Label:   red:blue  \r\nLink: " + LINKS[0] + b"\r\nLink: " + LINKS[1] + b"\r\n")
        wire = head + b"Connection: close\r\n\r\nabc"
        exchange(io.BytesIO(wire), "Blood", 100, True)
        exchange(io.BytesIO(head + b"\r\nabc"), "C#", 100, False)
        for broken in (wire[:-1], wire + b"x", wire.replace(b"abc", b"abd"),
                       wire.replace(LINKS[0], LINKS[1]), wire.replace(date(100), date(98)),
                       wire.replace(b"close", b"keep-alive"),
                       wire.replace(b"Length: 3", b"Length: 4"),
                       wire.replace(b"Length: 3", b"Length: 3\r\nTransfer-Encoding: chunked")):
            with self.subTest(wire=broken), self.assertRaises(AssertionError):
                exchange(io.BytesIO(broken), "Rattle", 100, True)

    @patch("bench.library.time.time", return_value=100)
    def test_stored_body(self, _clock):
        body = bytes(range(256)) * 256
        head = b"HTTP/1.1 200 OK\r\nDate: " + date(100) + b"\r\nContent-Length: 65536\r\n\r\n"
        exchange(io.BytesIO(head + body), "C#", 100, False, body)
        for wrong in (body[:-1], body[:-1] + b"x"):
            with self.assertRaises(AssertionError):
                exchange(io.BytesIO(head + wrong), "C#", 100, False, body)

    def test_dispatch(self):
        with (Path(__file__).parent / "csharp/dispatch.csv").open() as file:
            rows = list(csv.DictReader(file))
        with contextlib.redirect_stdout(io.StringIO()):
            dispatch_report(rows)
            for bad in (rows[:-1], rows + rows, [dict(rows[0], pending="99"), *rows[1:]],
                        [dict(rows[0], observed_ms="0"), *rows[1:]]):
                with self.assertRaises(ValueError):
                    dispatch_report(bad)

    def test_pressure(self):
        with Path(__file__).with_name("pressure.csv").open() as file:
            rows = list(csv.DictReader(file))
        held = next(row for row in rows if row["held"] == "1")
        with contextlib.redirect_stdout(io.StringIO()):
            pressure_report(rows)
            for bad in (rows[:-1], rows + rows, [dict(row, queue_after="0") if row is held else row for row in rows]):
                with self.assertRaises(ValueError):
                    pressure_report(bad)

    def test_writer_controls(self):
        folder = Path(__file__).parent / "csharp/writer_cost"
        for name in ("probe", "current", "default", "inline"):
            with (folder / (name + ".csv")).open() as file:
                rows = list(csv.DictReader(file))
            with self.subTest(name=name), contextlib.redirect_stdout(io.StringIO()):
                report(name, rows)
                for bad in (rows[:-1], [rows[1], rows[0], *rows[2:]],
                            [dict(rows[0], build="missing"), *rows[1:]],
                            [dict(rows[0], requests="64"), *rows[1:]]):
                    with self.assertRaises(ValueError):
                        report(name, bad)

    def test_writer_pairs(self):
        with Path(__file__).with_name("writers.csv").open() as f:
            rows = list(csv.DictReader(f))
        with contextlib.redirect_stdout(io.StringIO()):
            writers(rows)
        for bad in (rows[:-1], rows * 2, [r for r in rows if r["build"] != "before"]):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                writers(bad)

    def test_allocations(self):
        with (Path(__file__).parent / "csharp/inline.csv").open() as f:
            rows = list(csv.DictReader(f))
        with contextlib.redirect_stdout(io.StringIO()):
            allocations(rows)
        for bad in (rows[:-1], rows * 2, [dict(rows[0], total_alloc="0"), *rows[1:]],
                    [dict(rows[0], read_bytes="1"), *rows[1:]]):
            with self.assertRaises(ValueError):
                allocations(bad)

    def test_lanes(self):
        with Path(__file__).with_name("library.csv").open() as f:
            rows = list(csv.DictReader(f))
        four = [dict(row, lanes="4") for row in rows]
        with contextlib.redirect_stdout(io.StringIO()) as report:
            summarize(four)
        self.assertIn("4 concurrent clients", report.getvalue())
        for bad in ([rows[0], *four[1:]], [dict(row, lanes="3") for row in rows]):
            with self.assertRaises(ValueError):
                summarize(bad)

    def test_counters(self):
        with Path(__file__).with_name("library.csv").open() as f:
            rows = list(csv.DictReader(f))
        with contextlib.redirect_stdout(io.StringIO()):
            summarize(rows)
        for bad in (rows[:-1], rows * 2, [dict(rows[0], cpu_ns="1")], [dict(rows[0], peak_kib="1")]):
            with self.assertRaises(ValueError):
                summarize(bad)


if __name__ == "__main__":
    unittest.main()
