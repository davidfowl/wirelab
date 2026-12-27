"""Priorities, incomplete stops and cross-reader evidence for #235."""
import subprocess
import unittest

from .replay import HERE, control, report, series
from ..test_pressure import projected
from ...runtime_async.replay import timing


class Share(unittest.TestCase):
    def setUp(self):
        self.rows = report.records(HERE / "two.jsonl")

    def test_level(self):
        self.rows[4]["priority"]["threads"][0][0] = 0
        with self.assertRaisesRegex(ValueError, "thread snapshot"):
            series(self.rows, True)

    def test_readiness_timeout_is_no_stop(self):
        self.rows[6]["reports"] = self.rows[5]["reports"]
        with self.assertRaisesRegex(ValueError, "invalid ready timeout"):
            series(self.rows, True)

    def test_missing_dump_cannot_supply_success(self):
        row = self.rows[4]
        self.assertEqual(report.missing_dump(row), "partial 3 without dump after late first report")
        row["verdict"] = {"restart": True}
        with self.assertRaisesRegex(ValueError, "incomplete diagnostic"):
            report.missing_dump(row)

    def test_partial_dump_cannot_be_ignored(self):
        row = self.rows[4]
        row["third"] = self.rows[5]["third"]
        with self.assertRaisesRegex(ValueError, "incomplete diagnostic"):
            report.missing_dump(row)

    def test_unread_bytes_survive_one_report(self):
        cases = []
        for name in ("one", "two"):
            for row in report.records(HERE / f"{name}.jsonl")[:-2]:
                if row["verdict"].get("type") == "ShortWrite":
                    before = row["reports"]["2"]["pending"]
                    after = row["points"]["3"][0]["pending"]
                    cases.append((before, after))
                    report.missing_dump(row)
        self.assertIn((38, 28), cases)
        row = self.rows[4]
        row["points"]["3"][0]["pending"] = 27
        with self.assertRaisesRegex(ValueError, "invalid occupancy"):
            report.missing_dump(row)
        proc = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Carry.lean"],
            input="".join(f"{a} {b}\n" for a, b in cases + [(38, 27)]), text=True, timeout=60)
        self.assertEqual(proc.splitlines(), ["true"] * len(cases) + ["false"])

    def test_same_observation_opposite_tasks(self):
        offsets = report.records(HERE / "offset.jsonl")
        self.assertEqual(control.verify(offsets, self.rows[-1]["hosts"][1]),
                         [("offset", 1, "expected late, got order 3")])
        a, b = offsets[0], self.rows[11]
        for row, passed in ((a, 1), (b, 0)):
            self.assertEqual(report.traced(row), "order 3")
            self.assertEqual(row["reports"]["3"]["line"], "interrupted 1")
            self.assertEqual(row["observation"]["received_bytes"], 16 * 1024 * 1024)
            self.assertEqual(row["third"]["passed"], passed)
            self.assertEqual(set(timing(projected(row))), {"2", "3"})
        self.assertEqual(a["verdict"]["error"], b["verdict"]["error"])

    def test_complete_body_cancelled_decision(self):
        row = self.rows[11]
        self.assertEqual(report.traced(row), "order 3")
        self.assertEqual(row["third"]["cancelledAtCheck"], 1)
        self.assertEqual(row["third"]["passed"], 0)
        self.assertEqual(row["observation"]["reports"][1][0], "interrupted 3")
        ordinary = projected(row)
        self.assertEqual(set(timing(ordinary)), {"2", "3"})
        ordinary["observation"]["reports"][1][0] = "interrupted 2"
        with self.assertRaisesRegex(ValueError, "different mismatch"):
            timing(ordinary)
