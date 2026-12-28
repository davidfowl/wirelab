from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import gc_probe, report


class Split(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.header, cls.rows = report.read(report.HERE)

    def test_measured(self):
        self.assertEqual(sum(r["checked"] for r in self.rows), 720_000)
        self.assertEqual(sum(r["checked"] + r["warmup"] for r in self.rows), 1_080_000)
        for engine in ("jit", "aot"):
            orders = [tuple(r["arm"] for r in self.rows if r["engine"] == engine and r["batch"] == batch)
                      for batch in range(1, 7)]
            self.assertEqual(len(set(orders)), 6)

    def test_bad_run(self):
        for label, change in (
            ("missing repeat", lambda rows: rows.pop()),
            ("reused connection", lambda rows: rows[0].update(redials=19999)),
            ("wrong host", lambda rows: rows[0].update(binary="scoped/jit/Store.dll")),
            ("shared CPU", lambda rows: rows[0].update(client_cpus=[3])),
            ("lost final dial", lambda rows: rows[-1]["sockets"].update(established=3)),
            ("early drain", lambda rows: rows[-1].update(quiet_ns=249999999)),
            ("server omitted", lambda rows: rows[0]["server"].update(matched=0)),
            ("client skew", lambda rows: rows[0]["client"].update(cpu_ns=1)),
            ("wrong latency", lambda rows: rows[-1].update(p50_us=1e9)),
            ("truncated clock", lambda rows: rows[0].update(elapsed_ns=1)),
            ("throttling omitted", lambda rows: rows[-1]["cgroup"].pop("throttled_usec")),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                rows = deepcopy(self.rows)
                change(rows)
                report.validate(self.header, rows)

    def test_signed_residual(self):
        # A task scan starts before the process clock and can capture extra CPU.
        report.clock(dict(cpu_ns=8, groups_ns={"other": 10}, residual_ns=-2,
                          slices={"other": 1}, wait_ns={"other": 1}, matched=1,
                          renamed=0, added=0, lost=0))

    def test_swapped_binary(self):
        pins = self.header["builds"].copy()
        pins["scoped/Store"] = pins["stock/Store"]
        with self.assertRaisesRegex(ValueError, "host controls"):
            report.validate(self.header | {"builds": pins}, self.rows)
        with self.assertRaisesRegex(ValueError, "native library input"):
            report.recovery(report.HERE, pins)

    def test_probes(self):
        pins, samples = gc_probe.read(report.HERE)
        self.assertEqual(len(samples), 8)
        reference = self.header["builds"]
        for label, change in (
            ("short run", lambda rows: rows.pop()),
            ("reused", lambda rows: rows[1].update(redials=0)),
            ("early collection", lambda rows: rows[0]["active"].update(command="collect")),
            ("missing collection", lambda rows: rows[3]["forced"].update(command="sample")),
            ("lost collection", lambda rows: rows[-1]["forced"]["gc"].update(
                collections=rows[-1]["drained"]["gc"]["collections"])),
            ("not drained", lambda rows: rows[1]["drained"]["after"].update(established=1)),
            ("late arrival", lambda rows: rows[2]["warm"]["before"].update(established=3)),
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                rows = deepcopy(samples)
                change(rows)
                gc_probe.validate(pins, rows, reference)
        for path in ("stock/Store", "scoped/jit/Http11.dll", "close/load"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                value = reference[path] if path == "stock/Store" else "0" * 64
                gc_probe.validate(pins | {path: value}, samples, reference)

    def test_relabelled_failure(self):
        with TemporaryDirectory() as work:
            path = Path(work)
            for name in ("native.trace", "native.json"):
                (path / name).write_bytes((report.HERE / name).read_bytes())
            trace = path / "native.trace"
            trace.write_text(trace.read_text().replace("expect violates classified", "expect holds"))
            with self.assertRaisesRegex(ValueError, "recovery expectations"):
                report.recovery(path, self.header["builds"])
