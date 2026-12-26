import csv
from pathlib import Path
from statistics import median
import unittest

from .report import report, samples
from .run import orders, ROLES

HERE = Path(__file__).resolve().parent


def rows(filename):
    with (HERE / filename).open() as file:
        return list(csv.DictReader(file))


class Ownership(unittest.TestCase):
    def test_balanced(self):
        for builds in ROLES.values():
            for column in zip(*orders(builds)):
                self.assertCountEqual(column, builds * 2)

    def test_recordings(self):
        for filename in ("first.csv", "samples.csv"):
            first = filename == "first.csv"
            data = samples(rows(filename), first)
            self.assertTrue(list(report(data, first)))
            grouped = {}
            for (role, case, batch, build, _), (allocated, _, _) in data.items():
                grouped.setdefault((role, case, batch, build), []).append(allocated)
            for (role, case, batch, build), values in grouped.items():
                before = median(grouped[role, case, batch, "before"])
                saved = 0
                if build in ("status", "both"):
                    saved += 8240 if case == "reason4096" else 56
                if build in ("transfer", "both"):
                    saved += {"chunked1": 40, "chunked4": 88}.get(case, 24)
                if build in ("borrow", "direct"):
                    saved += {"fixed3": 152, "fixed4096": 4240}.get(case, 0)
                    if build == "borrow":
                        saved -= 16 / batch
                self.assertEqual(before - median(values), saved, (case, build))

    def test_invalid_run(self):
        data = rows("samples.csv")
        for altered in (data[:-1], data + data[:1], [dict(data[0], cpu_ns="0"), *data[1:]]):
            with self.assertRaises(ValueError):
                samples(altered)

    def test_pool(self):
        data = rows("pool.csv")
        self.assertCountEqual([(r["build"], r["case"]) for r in data],
                              [(b, c) for b in ("before", "upload")
                               for c in ("fixed1024", "chunked8180", "chunked8181")])
        for row in data:
            n = 3 if row["build"] == "before" else 2
            self.assertEqual(int(row["rents"]), n * int(row["count"]))
            self.assertEqual(int(row["capacity"]), 8192 * int(row["rents"]))
            self.assertEqual(int(row["peak"]), 8192 * n)

    def test_call_sites(self):
        code = {(row["build"], row["method"]): row for row in rows("codegen.csv")}
        self.assertEqual(code["both", "Line"]["code_bytes"], "absent")
        for name, calls in (("before", "1"), ("both", "0")):
            self.assertEqual(code[name, "CompleteClientReplyAsync"]["convert_all_calls"], calls)
