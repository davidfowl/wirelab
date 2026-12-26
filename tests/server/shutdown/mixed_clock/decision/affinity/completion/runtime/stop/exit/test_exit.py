"""Keep the original control failure and test the distinct overdue intervals."""
import json
from unittest import TestCase
from unittest.mock import patch

from .replay import HERE, SECOND, replay, timing


def read(name):
    return [json.loads(line) for line in (HERE / name).read_text().splitlines()]


class ExitTest(TestCase):
    def setUp(self):
        self.rows = read("controls.jsonl")
        self.normal, self.forward, self.slot = self.rows

    def test_original_clock_failure(self):
        rejected = read("rejected.jsonl")
        trace = rejected[0]["runtime"]["3"]
        a, b = trace["before"], trace["after"]
        self.assertEqual(b["cpu"] - a["cpu"], 1_028_588)
        self.assertEqual(b["cpuEnd"] - a["cpuBegin"], 1_027_215)
        with self.assertRaisesRegex(ValueError, "impossible CPU interval"):
            replay(rejected, controls=True)

    def test_distinct_timeouts(self):
        normal, forward, slot = replay(self.rows, controls=True)
        self.assertEqual(sum(normal[0][1]), 0)
        self.assertGreater(forward[0][1][0], 0)
        self.assertGreater(slot[0][1][4], 0)
        self.assertEqual(slot[0][1][:4], [0] * 4)

    def test_swapped_causes(self):
        for row, mode in ((self.forward, "slot"), (self.slot, "forward")):
            with patch.dict(row, stop_delay=mode), self.assertRaises(ValueError):
                timing(row)

    def test_missing_or_reordered(self):
        row = self.slot
        e = row["exit"]
        for key in e:
            with self.subTest(key=key), patch.dict(e), self.assertRaises(ValueError):
                del e[key]
                timing(row)
        for edit in (dict(cancel=e["entered"] - 1), dict(disposed=e["closed"] + 1),
                     dict(returned=e["cancel"] - 1), dict(released=e["closed"] + SECOND)):
            with self.subTest(edit=edit), patch.dict(e, edit), self.assertRaises(ValueError):
                timing(row)

    def test_cancel_return_is_not_transport_exit(self):
        w = self.normal["writers"][0]
        for delta in (-1, 1):
            with patch.dict(self.normal["exit"], returned=w["transport"] + delta):
                timing(self.normal)

    def test_no_restart_credit(self):
        with patch.dict(self.slot["verdict"], restart=True), self.assertRaises(ValueError):
            replay(self.rows, controls=True)

    def test_overlapping_callbacks(self):
        row = self.normal
        with patch.dict(row["exit"], entered=row["third"]["end"] - 1), self.assertRaises(ValueError):
            timing(row)

    def test_stray_lease_control(self):
        row = self.forward
        for name in ("decision", "third"):
            with patch.dict(row[name], receipt=1), self.assertRaisesRegex(ValueError, "lease"):
                timing(row)
        with patch.dict(row, received=row["start"]), self.assertRaisesRegex(ValueError, "lease"):
            timing(row)

    def test_early_receipt_does_not_prove_early_report_return(self):
        row = self.slot
        deadline = round(row["portable"]["2"]["origin"] * SECOND) + 2 * SECOND
        with patch.dict(row["writers"][0], printed=deadline + 1), self.assertRaisesRegex(ValueError, "slot"):
            timing(row)

    def test_premature_timer_in_timeout(self):
        arm = self.slot["clock"]["arm"]
        with patch.dict(self.slot["clock"], callback=arm + 950_000_000), self.assertRaises(ValueError):
            timing(self.slot)
