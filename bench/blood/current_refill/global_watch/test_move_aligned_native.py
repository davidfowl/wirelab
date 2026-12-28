"""Check the wake returned by the native election after a matching handover."""
from unittest.mock import patch
import unittest

from . import pace, release_move, test_natural_vacancy, test_release_move_native as fixture, test_storage, test_turn
from ..switch_build import change

SETUP = """
priv fn check(dir: view Directory, width: u64, now: u64, before: u64, slot: u64, expected: u64) {
    let (place, wake) = reserve_turn(dir, 0, width, now, before, true)
    assert place == slot
    assert wake == expected
}

priv fn prepare(dir: view Directory, parts: u64) -> u64 {
    let width = 8 / parts
    for part in 0..parts {
        for i in 0..width {
            bump(dir, part)
            publish_in(dir, part, width, i, NEVER, 0)
        }
    }
    // No idle slots. Zero means leave the existing poll cadence alone.
    check(dir, width, 150000000, 8, NEVER, 0)
    assert offer_slot(dir, 200000000, 8, 7)
    publish_in(dir, 0, width, 0, 201000000, 0)
    publish_in(dir, 0, width, 1, 202000000, 0)
    publish_in(dir, parts - 1, width, width - 1, 0, 220000000)
    bump(dir, parts - 1)
    publish_in(dir, parts - 1, width, width - 1, NEVER, 0)

    width
}
"""

CASES = """
priv fn schedule(dir: view Directory, parts: u64, mode: u64) {
    let width = prepare(dir, parts)
    // First eligible peer was idle before the donor released its place.
    let edge: u64 = 201000000 + 925000000
    check(dir, width, 400000000, 10, NEVER, 500000000)
    check(dir, width, 410000000, 8, NEVER, 0)
    check(dir, width, edge - 100000001, 10, NEVER, edge - 1)
    check(dir, width, edge - 100000000, 10, NEVER, edge)
    check(dir, width, edge - 99999999, 10, NEVER, edge)
    check(dir, width, edge - 1, 10, NEVER, edge)

    let due = edge + 50000000
    check(dir, width, edge, 10, NEVER, due)
    check(dir, width, due - 1, 10, NEVER, due)
    if mode == 0 {
        check(dir, width, due, 10, 0, 0)
    } else if mode == 1 {
        // The previous oldest returned. Confirm its successor from scratch.
        publish_in(dir, 0, width, 0, NEVER, 0)
        check(dir, width, due, 10, NEVER, due + 50000000)
        check(dir, width, due + 49999999, 10, NEVER, due + 50000000)
        check(dir, width, due + 50000000, 10, 1, 0)
    } else if mode == 2 {
        publish_in(dir, 0, width, 0, NEVER, 0)
        publish_in(dir, 0, width, 1, NEVER, 0)
        check(dir, width, due, 10, NEVER, 0)
        return
    } else {
        // An intervening refill invalidates even an unchanged oldest.
        publish_in(dir, parts - 1, width, width - 1, 0, due)
        bump(dir, parts - 1)
        publish_in(dir, parts - 1, width, width - 1, NEVER, 0)
        check(dir, width, due, 10, NEVER, 0)
        check(dir, width, due + 1, 12, NEVER, due + 50000001)
        check(dir, width, due + 50000001, 12, 0, 0)
    }
    finish_turn(dir, false)
}

priv fn exercise(parts: u64) {
    for mode in 0..4 {
        let group = directory(8, parts)
        defer close_directory(move group)
        group.with { dir => schedule(dir, parts, mode) }
    }
}

test "aligned after release" {
    exercise(1)
    exercise(2)
    exercise(4)
}
"""


INTERRUPTED = """
test "departure during election" {
    let group = directory(8, 2)
    defer close_directory(move group)
    group.with { dir =>
        let width = prepare(dir, 2)
        check(dir, width, 400000000, 10, NEVER, 0)
        assert history(dir) == 11
    }
}
"""


def program(src, cases=CASES):
    helper = test_turn.boundary.function(src, "next_idle_check")
    with patch.object(fixture, "CASES", helper + "\n" + SETUP + cases):
        return fixture.program(src)


class MoveAlignedNative(unittest.TestCase):
    def test_interrupted(self):
        # Simulate another watch publishing a vacancy after the decision
        # but before the final epoch check. Its old 500 ms wake must vanish.
        call = "let place = elect(dir, mut turn, part, width, now, queued)"
        src = pace.align(release_move.room(test_natural_vacancy.source()))
        code = program(change(src, call, call + """
        if now == 400000000 { publish_in(dir, 1, width, 0, 0, now) }"""), INTERRUPTED)
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        stale = change(code, "turn.slot = NEVER\n            return (NEVER, 0)",
                       "turn.slot = NEVER\n            return (NEVER, turn.wake)")
        status, log = test_storage.native(stale)
        self.assertEqual(status, 1, log)
        self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:check\b")

    def test_wake(self):
        released = release_move.room(test_natural_vacancy.source())
        code = program(pace.align(released))
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for name, variant in (
                ("defer busy", program(pace.pace(released))),
                ("ignore release", change(code, "if released > turn.moved", "if false")),
                ("drop cap", change(code, "if left < CROWD_INTERVAL_NS { left } else { CROWD_INTERVAL_NS }", "left")),
                ("oversleep", change(code, "let left = 925000000 - age", "let left = 925000001 - age")),
                ("stale wake", change(code, "turn.reserved || history(dir) != before { return (NEVER, 0)",
                                      "turn.reserved || history(dir) != before { return (NEVER, turn.wake)")),
                ("short grace", change(code, "turn.until = now + GRACE_NS", "turn.until = now + GRACE_NS - 1")),
                ("inherit notice", change(code, "turn.slot != pick.slot || turn.since != pick.oldest || ", ""))):
            with self.subTest(name=name):
                status, log = test_storage.native(variant)
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:check\b")
