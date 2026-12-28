"""An earlier notice cannot justify immediate commitment after handover."""
import gzip
import json
from pathlib import Path
import subprocess
from unittest import TestCase

from . import edge_check, notice, notice_check

HERE = Path(__file__).parent


class Notices(TestCase):
    def test_marked_repeats(self):
        args = []
        for name in ("first", "reverse"):
            rows = list(notice_check.recorded(HERE/f"notice-{name}.jsonl", name == "reverse"))
            self.assertEqual([r["name"] for r in rows if not r["passed"]], ["delayed"])
            for row in rows:
                a, b, _ = row["marks"]
                args.append(",".join(map(str, a[2:4] + b[2:4])))
        args.extend(["0,1,0,1", "0,1,1,1", "0,1,0,2"])
        output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                          HERE/"Notice.lean", *args], text=True)
        self.assertEqual(output.splitlines(), ["false"] * 6 + ["true", "false", "false"])

    def test_unobserved_departure(self):
        _, _, row = notice_check.recorded(HERE/"notice-first.jsonl", False)
        row["marks"][1][3] -= 1
        with self.assertRaisesRegex(ValueError, "departure"):
            notice_check.verify(row, "fresh")

    def test_early_confirmation(self):
        _, _, row = notice_check.recorded(HERE/"notice-first.jsonl", False)
        row["marks"][2][4] -= 1
        with self.assertRaisesRegex(ValueError, "fresh grace"):
            notice_check.verify(row, "fresh")

    def test_ordinary(self):
        for suffix, misses in (("", ["planned"]), ("-reverse", [])):
            with gzip.open(HERE/f"renew{suffix}.jsonl.gz", "rt") as stream:
                rows = list(map(json.loads, stream))
            for row, (arm, case) in zip(rows, edge_check.order(bool(suffix), notice.RENEW), strict=True):
                edge_check.verify(row, arm, case, notice.RENEW)
                if case in ("return", "planned", "paused"):
                    self.assertTrue(row["announced"])
            self.assertEqual([r["case"] for r in rows if not r["passed"]], misses)
