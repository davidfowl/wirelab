from fractions import Fraction
from unittest import TestCase
from unittest.mock import patch

from . import report


class Prompt(TestCase):
    def setUp(self):
        self.pins, self.rows = report.turnover.base.read(report.HERE / "trials.jsonl")

    def test_all_launches(self):
        report.check(self.pins, self.rows)
        self.assertEqual(len(self.rows), 28)
        self.assertEqual(sum(r["cycles"][0]["checked"] for r in self.rows), 2_688_000)
        self.assertEqual(len({tuple(r["server"] for r in self.rows if r["batch"] == i
                                    and r["server"] in report.ARMS) for i in range(1, 7)}), 6)

    def test_pairing_ignores_reference_and_diagnostics(self):
        with patch("builtins.print"):
            paced, whole = report.compare(self.rows)
        for n in range(6):
            by_arm = {r["server"]: r["cycles"][0] for r in self.rows if r["batch"] == n + 1}
            groups = [by_arm[arm] for arm in ("direct", "shipping", "copy")]
            for records, cpu, phase in [(paced, "cpu_ns", "end"), (whole, "group_cpu_ns", "empty")]:
                self.assertEqual(records[n], [g[cpu] for g in groups] + [g[phase]["pss"]["Pss"] for g in groups])

    def test_total_is_not_median(self):
        for values, expected in [([99] * 4 + [104] * 2, 604), ([101] * 4 + [96] * 2, 596)]:
            rows = [[100, value, 100, 2, 1, 2] for value in values]
            self.assertEqual(report.aggregate(rows), Fraction(expected, 600))
            self.assertEqual(report.gates.decision(rows), (expected > 600, True))

    def test_substituted_client_and_compiler_input(self):
        for key in ("client", "direct/jit/Http11.dll", "shipping/jit/Http11.dll"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "archived build changed"):
                report.check(self.pins | {key: "0" * 64}, self.rows)

    def test_reference_and_repeat(self):
        for index, key, wrong in ((0, "processes", 1), (1, "senders", 4),
                                  (3, "binary", self.pins["shipping/Store"])):
            with self.subTest(index=index), patch.dict(self.rows[index], {key: wrong}), self.assertRaises(ValueError):
                report.check(self.pins, self.rows)
        self.pins["copy/Store"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "artifact"):
            report.check(self.pins, self.rows)

    def test_missing_cost_or_work(self):
        for key, wrong in (("group_cpu_ns", 1), ("client_cpu_ns", 0), ("checked", 95_999),
                           ("quiet_ns", 1), ("final_checked", 999), ("empty_ns", 1)):
            with self.subTest(key=key), patch.dict(self.rows[2]["cycles"][0], {key: wrong}), self.assertRaises(ValueError):
                report.check(self.pins, self.rows)
        self.rows.pop()
        with self.assertRaises(ValueError):
            report.check(self.pins, self.rows)

    def test_no_offset_between_gates(self):
        rows = [[100, 100, 100, 3, 2, 3] for _ in range(6)]
        self.assertTrue(all(report.targets([rows, rows], dict(ready=6, end=6)).values()))
        self.assertFalse(report.targets([rows, rows], dict(ready=6, end=5))["end PSS vs nginx"])
        rows[-1][-1] = 2
        self.assertFalse(report.targets([rows, rows], dict(ready=6, end=6))["paced PSS vs both controls"])

    def test_codegen_only_requires_matching_library_and_distinct_hosts(self):
        key = "shipping/jit/Http11.dll"
        codegen = self.pins | {key: self.pins["direct/jit/Http11.dll"]}
        self.assertTrue(report.distinct_builds(codegen, True))
        self.assertFalse(report.distinct_builds(codegen, False))
        self.assertFalse(report.distinct_builds(self.pins, True))
        for name in ("Store", "Probe"):
            same = codegen | {"shipping/" + name: codegen["direct/" + name]}
            self.assertFalse(report.distinct_builds(same, True))
