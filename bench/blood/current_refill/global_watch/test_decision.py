"""Controlled changes to timing records and the extracted native wake policy."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import build, decision, fixed, model, pace, test_turn

HERE = Path(__file__).parent
ROWS = [json.loads(line) for line in (HERE / "decision.jsonl").read_text().splitlines()]
ORDER = decision.order(False)


class Decisions(unittest.TestCase):
    def test_observations(self):
        results = [decision.assess(row, exp)[0] for row, exp in zip(ROWS, ORDER, strict=True)]
        self.assertEqual([i for i, ok in enumerate(results) if not ok], [9])
        for row, exp in zip(ROWS, ORDER, strict=True):
            with self.assertRaises(ValueError):
                decision.assess(dict(row, checked=row["checked"][:-1]), exp)

    def test_corrupt_trace(self):
        row = ROWS[9]
        first, final = row["marks"]
        for i in (3, 4, 5, 6):
            fields = final.split()
            fields[i] = str(int(fields[i]) - 1)
            with self.assertRaisesRegex(ValueError, "identity"):
                decision.assess(dict(row, marks=[first, " ".join(fields)]), ORDER[9])
        fields = final.split()
        fields[1] = str(int(first.split()[1]) + 49_999_999)
        with self.assertRaisesRegex(ValueError, "grace"):
            decision.assess(dict(row, marks=[first, " ".join(fields)]), ORDER[9])
        with self.assertRaisesRegex(ValueError, "deadline"):
            decision.assess(dict(row, waiter_ok=True), ORDER[9])
        with self.assertRaisesRegex(ValueError, "return"):
            decision.assess(dict(ROWS[2], announced=False), ORDER[2])

    def test_recheck(self):
        model.check("aligned", module="Recheck")
        for mode in ("short", "inherit"):
            model.check(mode, "wrong = TRUE", module="Recheck")

    def test_timer(self):
        source = pace.align(fixed.fix((HERE / "directory.blood.in").read_text()))
        base = subprocess.check_output(["git", "show", build.spacing.BASE + ":src/blood/room.blood"],
                                       cwd=build.spacing.ROOT, text=True)
        helper = test_turn.boundary.function(build.switch(base, same=True, trace=False), "next_idle_check")
        cases = """
priv fn check_timer(dir: view Directory) {
    publish_in(dir, 0, 2, 0, NEVER)
    publish_in(dir, 0, 2, 1, NEVER)
    let (busy, fast) = reserve_turn(dir, 0, 2, 100000000, 0, true)
    assert busy == NEVER && fast == 0
    publish_in(dir, 0, 2, 0, 10000000)
    publish_in(dir, 0, 2, 1, 20000000)
    dir.gate.with { turn => turn.moved = 120000000 }
    let (waiting, wake) = reserve_turn(dir, 0, 2, 910000000, 0, true)
    assert waiting == NEVER && wake == 935000000
    let (notice, due) = reserve_turn(dir, 0, 2, wake, 0, true)
    assert notice == NEVER && due == 985000000
    let (early, same) = reserve_turn(dir, 0, 2, due - 1, 0, true)
    assert early == NEVER && same == due
    publish_in(dir, 0, 2, 0, NEVER)
    let (changed, later) = reserve_turn(dir, 0, 2, due, 0, true)
    assert changed == NEVER && later == due + GRACE_NS
    let (place, _) = reserve_turn(dir, 0, 2, later, 0, true)
    assert place == 1
}

test "wake must recheck" {
    let group = directory(2, 1)
    defer close_directory(move group)
    group.with { dir => check_timer(dir) }
}
"""
        with patch.object(test_turn, "CASES", cases):
            status, log = test_turn.run(source, helper)
            self.assertEqual(status, 0, log)
            broken = build.change(source, "turn.until = now + GRACE_NS", "turn.until = now")
            status, log = test_turn.run(broken, helper)
            self.assertEqual(status, 1, log)
            self.assertIn("assertion_failed in wire:check_timer", log)
