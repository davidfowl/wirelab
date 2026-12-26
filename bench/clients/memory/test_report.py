"""Check sampling order, denominators, collection barriers and memory totals."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from . import codegen, report, run

ROOT = Path(__file__).parent


class ReportTests(unittest.TestCase):
    def test_replay(self):
        with redirect_stdout(StringIO()):
            table = report.memory(ROOT / "memory.csv")
            report.timing(ROOT / "timing.csv")
            report.timing(ROOT / "repeat.csv", run.REPEAT)
            report.synchronous(ROOT / "local.csv")
            report.interleaved(ROOT / "shared.csv")
        self.assertEqual(set(table), set(run.PROBES))

    def test_controls_are_one_binary(self):
        before = run.command(ROOT, "before")
        self.assertEqual(before, run.command(ROOT, "copy"))
        self.assertEqual(before[:-1], run.command(ROOT, "httpclient")[:-1])
        self.assertEqual(run.command(ROOT, "workstation")[:-1], run.command(ROOT, "empty-ws")[:-1])
        self.assertNotEqual(before, run.command(ROOT, "both"))

    def test_positions_and_neighbors(self):
        orders = [run.order(run.TIMED, i) for i in range(6)]
        self.assertTrue(all(set(column) == set(run.TIMED) for column in zip(*orders)))
        self.assertEqual(len({(a, b) for row in orders for a, b in zip(row, row[1:])}), 30)

    def test_incomplete_probe(self):
        rows = report.read(ROOT / "memory.csv", run.MEMORY)
        for key, value in (("stage", "warm"), ("server_gc", "0"), ("requests", "1"),
                           ("anon_other_rss_kib", "999999"), ("gen2", "0"), ("compacted", "0")):
            altered = [*rows[:3], dict(rows[3], **{key: value}), *rows[4:]]
            with self.subTest(key=key), patch.object(report, "read", return_value=altered):
                with self.assertRaises(ValueError):
                    report.memory(ROOT)

    def test_bad_timing(self):
        rows = report.read(ROOT / "timing.csv", run.COST)
        for key, value in (("order", "1"), ("client", "both"), ("cpu_us", "nan"),
                           ("rss_kib", "0"), ("requests", "2")):
            altered = [dict(rows[0], **{key: value}), *rows[1:]]
            with self.subTest(key=key), patch.object(report, "read", return_value=altered):
                with self.assertRaises(ValueError):
                    report.timing(ROOT)

    def test_lost_saving(self):
        rows = report.read(ROOT / "local.csv", "round order field framing build n cpu_ns bytes".split())
        for row in rows:
            if row["build"] == "both":
                row["bytes"] = "99999"
        with patch.object(report, "read", return_value=rows), redirect_stdout(StringIO()):
            with self.assertRaisesRegex(ValueError, "saving"):
                report.synchronous(ROOT / "local.csv")

    def test_lost_name_saving(self):
        rows = report.read(ROOT / "local.csv", "round order field framing build n cpu_ns bytes".split())
        for row in rows:
            if row["build"] == "both" and row["field"] == "Content-Type":
                row["bytes"] = str(float(row["bytes"]) + 96)
        with patch.object(report, "read", return_value=rows), redirect_stdout(StringIO()):
            with self.assertRaisesRegex(ValueError, "known name"):
                report.synchronous(ROOT / "local.csv")

    def test_jit_sites(self):
        rows = report.read(ROOT / "codegen.csv", codegen.COLUMNS)
        data = {(row["build"], row["method"]): row for row in rows}
        self.assertEqual(len(rows), 4)
        for build, calls, comparisons in (("before", 1, 4), ("both", 0, 5)):
            send = data[build, "SendCoreAsync.MoveNext"]
            field = data[build, "FieldName"]
            self.assertEqual(int(send["options_ctor"]), calls)
            self.assertEqual(int(field["ascii_compare"]), comparisons)
            self.assertEqual(int(field["normalize"]), 1)
        self.assertEqual(int(data["before", "SendCoreAsync.MoveNext"]["newsfast"]),
                         int(data["both", "SendCoreAsync.MoveNext"]["newsfast"]) + 1)

    def test_extract_needs_both_methods(self):
        snippet = """; Assembly listing for method Http11.ClientConnection+<SendCoreAsync>d__1:MoveNext():this (FullOpts)
    call CORINFO_HELP_NEWSFAST
; Total bytes of code 42
; Assembly listing for method Wire:FieldName(test) (FullOpts)
    call [Wire:NormalizeName(test)]
; Total bytes of code 71
"""
        rows = list(codegen.extract(snippet, "control"))
        self.assertEqual(rows[0][2:4], (42, 1))
        self.assertEqual(rows[1][-1], 1)
        for wrong in (snippet * 2, snippet.replace("FullOpts", "Tier0"), snippet.replace("71", "unknown")):
            with self.assertRaises(ValueError):
                list(codegen.extract(wrong, "control"))

    def test_shared_controls(self):
        rows = report.read(ROOT / "shared.csv", report.shared.COLUMNS)
        for key, value in (("process", "3"), ("client", "copy"), ("cpu_ns", "0"), ("n", "1")):
            with self.subTest(key=key), patch.object(report, "read", return_value=[dict(rows[0], **{key: value}), *rows[1:]]):
                with self.assertRaises(ValueError):
                    report.interleaved(ROOT / "shared.csv")
