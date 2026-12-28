from copy import deepcopy
import unittest

from . import report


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
