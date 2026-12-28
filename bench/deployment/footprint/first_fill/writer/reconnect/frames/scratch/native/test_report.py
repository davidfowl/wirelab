import unittest
from unittest.mock import patch

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.turnover.base.read(report.HERE / "trials.jsonl")

    def rejected(self):
        with self.assertRaises(ValueError):
            report.check(self.pins, self.rows)

    def test_complete(self):
        report.check(self.pins, self.rows)
        self.assertEqual(len(self.rows), 22)
        self.assertEqual(sum(r["cycles"][0]["checked"] for r in self.rows), 2_112_000)
        self.assertEqual([r["server"] for r in self.rows[-4:]],
                         ["stock-probe", "scratch-probe", "scratch-probe", "stock-probe"])

    def test_canonical_triples(self):
        with patch("builtins.print"):
            paced, all_cpu = report.compare(self.rows)
        for batch in range(6):
            arms = {r["server"]: r["cycles"][0] for r in self.rows[3*batch:3*batch+3]}
            ordered = [arms[k] for k in ("stock", "scratch", "repeat")]
            for result, cpu, sample in ((paced, "cpu_ns", "end"), (all_cpu, "group_cpu_ns", "empty")):
                self.assertEqual(result[batch], [g[cpu] for g in ordered] +
                                 [g[sample]["pss"]["Pss"] for g in ordered])

    def test_missing_probe(self):
        self.rows.pop()
        self.rejected()

    def test_wrong_order(self):
        self.rows[0], self.rows[1] = self.rows[1], self.rows[0]
        self.rejected()

    def test_duplicate_artifact(self):
        self.pins["scratch/jit/Http11.dll"] = self.pins["stock/jit/Http11.dll"]
        self.rejected()

    def test_explicit_folder_compares_binaries(self):
        with patch.object(report, "artifacts", return_value={}), self.assertRaises(ValueError):
            report.check(self.pins, self.rows, report.HERE)

    def test_repeat_uses_stock(self):
        self.rows[2]["binary"] = self.pins["scratch/Store"]
        self.rejected()

    def test_duplicate_trace(self):
        self.rows[2]["cycles"] = self.rows[0]["cycles"]
        self.rejected()

    def test_final_reply_missing(self):
        self.rows[1]["cycles"][0]["final_checked"] -= 1
        self.rejected()

    def test_early_gate(self):
        self.rows[1]["cycles"][0]["release_lag_ns"][0] = -1
        self.rejected()

    def test_uncollected_probe(self):
        group = self.rows[-1]["cycles"][0]
        group["collected"]["gc"]["collections"] = group["quiet"]["gc"]["collections"]
        self.rejected()


class Paused(unittest.TestCase):
    def test_pauses(self):
        from copy import deepcopy
        import json
        from . import prefixes
        pins, _ = report.turnover.base.read(report.HERE / "trials.jsonl")
        rows = [json.loads(s) for s in (report.HERE / "paused.jsonl").read_text().splitlines()]
        prefixes.check(rows, pins)
        for name, alter in (
            ("short hold", lambda r: r["samples"]["first"].update(wait_ns=1)),
            ("missing socket", lambda r: r["samples"]["grown"].update(peers=999)),
            ("swapped executable", lambda r: r.update(binary=pins["scratch/Store"])),
            ("duplicate", lambda r: r.update(samples=rows[2]["samples"])),
            ("no reuse", lambda r: r.update(checked=2000)),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                edited = deepcopy(rows)
                alter(edited[0])
                prefixes.check(edited, pins)

    def test_followup_layout_and_probes(self):
        from copy import deepcopy
        import json
        from . import prefixes
        pins, _ = report.turnover.base.read(report.HERE / "trials.jsonl")
        rows = [json.loads(s) for s in (report.HERE / "followup.jsonl").read_text().splitlines()]
        prefixes.check(rows, pins, extra=True)
        self.assertEqual(len(rows), 26)
        self.assertEqual(b"".join(v for _, v in prefixes.STEPS), prefixes.DIRECT[-1][1])
        self.assertEqual(len(prefixes.DIRECT[-1][1].split(b"\r\n")[-1]), 257)
        for name, alter in (
            ("missing probe", lambda rs: rs.pop()),
            ("different schedule", lambda rs: rs[18].update(samples=rs[19]["samples"])),
            ("missing counter", lambda rs: rs[19]["samples"]["grown"].pop("gc")),
            ("unmatched host", lambda rs: rs[18].update(binary=pins["stock/Store"])),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                edited = deepcopy(rows)
                alter(edited)
                prefixes.check(edited, pins, extra=True)
