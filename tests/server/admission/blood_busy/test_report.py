"""Regressions for the saved busy-client schedules and timing controls."""
import gzip
import json
import unittest

from . import report


class BusyEvidence(unittest.TestCase):
    def setUp(self):
        with gzip.open(report.ARCHIVE, "rt") as stream:
            self.header = json.loads(next(stream))
            self.rows = list(map(json.loads, stream))

    def check(self, index=1):
        case = list(report.schedule())[index]
        return report.summarize(self.rows[index], case, self.header["cpus"])

    def test_saved_outcomes(self):
        rows = report.replay(report.ARCHIVE)
        self.assertEqual(report.render(rows), (report.HERE / "summary.csv").read_text())
        regular = [r for r in rows if not r["hold_ms"]]
        self.assertEqual(len(regular), 16)
        self.assertEqual(sum(r["failed"] for r in regular), 3)
        self.assertEqual(sum(r["unattempted"] for r in regular), 60)
        self.assertEqual(sum(r.get("retired_before_attempt", 0) for r in regular), 2)
        self.assertEqual(sum(r.get("before_suffix", 0) for r in regular), 1280)
        self.assertEqual([r["failed"] for r in rows[-2:]], [1, 0])
        self.assertTrue(all(r["waiter_ms"] > 0 for r in rows))

    def test_missing_attempt(self):
        self.rows[1]["clients"][0]["sends"].pop()
        with self.assertRaisesRegex(ValueError, "missing initial reply"):
            self.check()

    def test_eof_without_send(self):
        self.rows[1]["clients"][0]["sent"].pop()
        with self.assertRaisesRegex(ValueError, "EOF without send"):
            self.check()

    def test_early_waiter(self):
        self.rows[1]["waiter"]["start"] = self.rows[1]["start_ns"]
        with self.assertRaisesRegex(ValueError, "order"):
            self.check()

    def test_contradictory_waiter(self):
        self.rows[1]["waiter"]["error"] = "timeout"
        with self.assertRaisesRegex(ValueError, "contradictory"):
            self.check()

    def test_invented_read_ahead(self):
        lines = self.rows[1]["events"]
        i = next(i for i, s in enumerate(lines) if " read " in s)
        lines[i] = lines[i].replace(" read ", " buffered ")
        with self.assertRaisesRegex(ValueError, "without prior input"):
            self.check()

    def test_early_sample_then_normal_retirement(self):
        lines = self.rows[1]["events"]
        i, = [i for i, s in enumerate(lines) if " selected " in s]
        _, worker, _, mark = lines[i].split()
        lines[i] = f"{int(mark) + 99_999_999} {worker} selected {mark}"
        with self.assertRaisesRegex(ValueError, "early idle decision"):
            self.check()

    def test_unlogged(self):
        self.rows[1]["events"] = []
        with self.assertRaisesRegex(ValueError, "identities differ"):
            self.check()

    def test_lost_control_pause(self):
        self.rows[16]["clients"][0]["peeks"][0][1] -= 400_000_000
        with self.assertRaisesRegex(ValueError, "order"):
            self.check(16)
