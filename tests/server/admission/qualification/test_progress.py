import json
from pathlib import Path
import unittest

from . import progress as p


class Progress(unittest.TestCase):
    def test_schedule(self):
        cases = p.cases()
        self.assertEqual([(r["repeat"], r["apart"], r["logged"]) for r in cases],
                         [(1, True, False), (1, True, True), (1, False, False), (1, False, True),
                          (2, False, True), (2, False, False), (2, True, True), (2, True, False)])

    def test_csharp_losses(self):
        rows = []
        for file in ("placements.jsonl", "repeat.jsonl"):
            path = Path(p.gap.__file__).parent / "results" / file
            for line in path.read_text().splitlines():
                summary = json.loads(line)
                if summary["name"].endswith(("ordinary", "observed")):
                    rows.append(p.csharp(summary, summary["name"].endswith("observed")))
        self.check_rows(rows, 128, 16, 6, 3)
        self.assertEqual(sum(len(r.get("before_verify_ms", [])) for r in rows), 3)

    def test_blood_losses(self):
        rows = [p.blood_row(trace, r) for trace, r in p.report.launches(p.report.ARCHIVE)
                if not r["split"] and not r["hold_ms"]]
        self.check_rows(rows, 8, 8, 3, 2)

    def check_rows(self, rows, slots, total, failed, retired):
        self.assertEqual(len(rows), total)
        misses = [r for r in rows if not p.passed(r, slots)]
        self.assertEqual(len(misses), failed)
        self.assertEqual(sum(r["failed"] for r in misses), failed)
        self.assertEqual(sum(r.get("retired_before_attempt", 0) for r in misses), retired)
        self.assertEqual(sum("retired_before_attempt" not in r for r in misses), failed - retired)
        good = next(r for r in rows if p.passed(r, slots))
        for key, value in (("waiter_ok", False), ("complete", False), ("replies", 0),
                           ("unattempted", 1), ("failed", 1), ("waiter_ms", None)):
            self.assertFalse(p.passed(dict(good, **{key: value}), slots))
