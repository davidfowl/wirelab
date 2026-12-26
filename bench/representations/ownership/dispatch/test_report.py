"""Check exact medians for the recorded runtime, never a timing threshold."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest

from .report import costs, read, report, socket_costs, verify
from .run import CASES, packets

ROOT = Path(__file__).resolve().parent


class DispatchTests(unittest.TestCase):
    def test_allocations(self):
        rows = read(ROOT / "alloc.csv")
        data = costs(rows)
        for row in rows:
            key = row["build"], row["case"], row["mode"]
            self.assertEqual(int(row["allocated_bytes"]) / int(row["n"]), data[key])
        for (build, case, mode), value in data.items():
            saved = {"fixed3": 152, "fixed4096": 4240}.get(case, 0)
            if build == "before":
                saved = 0
            if mode == "suspended" and build == "after":
                saved -= 16
            self.assertEqual(data["before", case, mode] - value, saved)
        self.assertEqual(data["reuse", "fixed3", "suspended"], 496)
        self.assertEqual(data["reuse", "fixed4096", "suspended"], 496)

    def test_corrupt_allocation(self):
        data = read(ROOT / "alloc.csv")
        for altered in (data[:-1], data + data[:1], [dict(data[0], n="1"), *data[1:]]):
            with self.assertRaises(ValueError):
                costs(altered)

    def test_schedule(self):
        with redirect_stdout(StringIO()):
            report(ROOT)

    def test_corrupt_pair(self):
        for field, value in (("signature", "changed"), ("cpu_ns", "nan"), ("n", "0"), ("order", "2")):
            data = read(ROOT / "socket.csv")
            data[0][field] = value
            with self.subTest(field=field), self.assertRaises(AssertionError), redirect_stdout(StringIO()):
                verify(data, CASES, 32)

    def test_packets(self):
        for name in ("large_body", "split_body"):
            heads, body = packets(name)
            self.assertEqual(len(body), 3 if name == "split_body" else 4096)
            for i, head in enumerate(heads):
                self.assertTrue(head.endswith(b"\r\n\r\n"))
                self.assertEqual(b"Connection: close\r\n" in head, bool(i))
                self.assertEqual(b"Expect: 100-continue\r\n" in head, name == "split_body")
                self.assertIn(b"Content-Length: %d\r\n" % len(body), head)

    def test_socket_meter(self):
        rows = read(ROOT / "meter.csv")
        signatures = {r["case"]: r["signature"] for r in read(ROOT / "socket.csv")}
        socket_costs(rows, signatures)
        for altered in (rows[:-1], rows + rows[:1], [dict(rows[0], signature="changed"), *rows[1:]]):
            with self.assertRaises(ValueError):
                socket_costs(altered, signatures)

    def test_codegen(self):
        rows = read(ROOT / "codegen.csv")
        self.assertEqual(len(rows), 6)
        self.assertCountEqual([(r["build"], r["method"]) for r in rows if int(r["code_bytes"]) > 0],
                              [(b, m) for b in ("before", "after", "reuse")
                               for m in ("Session", "DispatchAsync")])
