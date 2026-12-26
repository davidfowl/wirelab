"""Keep timeout attribution distinct from an observed late stop."""
import json
from unittest import TestCase
from unittest.mock import patch

from .capture import PLACEMENTS, observe
from .replay import HERE, SECOND, replay, timing


def read(placement):
    return [json.loads(line) for line in (HERE / f"{placement}.jsonl").read_text().splitlines()]


class ObserverTests(TestCase):
    def test_both_timeout_witnesses(self):
        for placement in PLACEMENTS:
            records = read(placement)
            normal, forced = replay(records, placement, controls=True)
            self.assertLess(normal[6], 2 * SECOND)
            self.assertGreater(forced[6], 2 * SECOND)
            self.assertEqual(forced[4] > 2 * SECOND, placement == "inline")
            self.assertGreaterEqual(forced[2], 1_200_000_000)

    def test_swapped_placement(self):
        for old, new in zip(PLACEMENTS, reversed(PLACEMENTS)):
            record = read(old)[1]
            with self.assertRaisesRegex(ValueError, "placement"):
                timing(record, new)
            with patch.dict(record, placement=new), self.assertRaisesRegex(ValueError, "sample"):
                timing(record, new)

    def test_no_observer_wait_cycle(self):
        with self.assertRaisesRegex(ValueError, "ordinary writer"):
            observe(None, "commit", placement="joined")

    def test_no_restart_on_overrun(self):
        rows = read("joined")
        rows[1]["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "original timeout"):
            replay(rows, "joined", controls=True)

    def test_neither_order_implies_when_cancel_returns(self):
        for placement in PLACEMENTS:
            row = read(placement)[0]
            for delta in (-1, 1):
                with patch.dict(row["exit"], returned=row["writers"][0]["transport"] + delta):
                    timing(row, placement)

    def test_between_samples_is_outside_first_read(self):
        row = read("inline")[1]
        deadline = round(row["portable"]["2"]["origin"] * SECOND) + 2 * SECOND
        row["decision"]["end"] = deadline
        self.assertGreater(row["third"]["start"], deadline)
        with self.assertRaisesRegex(ValueError, "outside first sample"):
            timing(row, "inline")

    def test_cannot_charge_task_read_before_grace(self):
        row = read("joined")[1]
        row["clock"]["callback"] = row["clock"]["arm"] + 950_000_000
        with self.assertRaisesRegex(ValueError, "unordered"):
            timing(row, "joined")

    def test_guard_does_not_identify_cost_inside_clock_gap(self):
        row = read("inline")[0]
        args, expected, _ = timing(row, "inline")
        row["decision"]["start"] -= 1
        changed, new_expected, _ = timing(row, "inline")
        self.assertNotEqual(args, changed)
        self.assertEqual(new_expected[0], expected[0] + 1)
        self.assertEqual(sum(new_expected[:2]), sum(expected[:2]))

    def test_timeout_keeps_the_actual_read_window(self):
        rows = read("joined")
        row = rows[1]
        row["portable"]["2"]["stamps"] = [row["reads"]["2"]["resume"] / SECOND,
                                         row["lines"][1][1] / SECOND]
        with self.assertRaisesRegex(ValueError, "reader bracket"):
            replay(rows, "joined", controls=True)
