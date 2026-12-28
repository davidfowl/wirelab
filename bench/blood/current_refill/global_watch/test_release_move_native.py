"""Replay a release between the offer and idle confirmation in the native directory."""
from unittest.mock import patch
import unittest

from . import release_move, test_natural_vacancy as fixture, test_storage, test_turn
from ..switch_build import change

CASES = """
priv fn publish(dir: view Directory, part: u64, width: u64, place: u64, stamp: u64, released: u64) {
    publish_in(dir, part, width, place, stamp, released)
}

priv fn check(dir: view Directory, parts: u64, mode: u64) {
    let width = 8 / parts
    for part in 0..parts {
        for place in 0..width {
            bump(dir, part)
            publish(dir, part, width, place, NEVER, 0)
        }
    }
    let donor = (parts - 1) * width + 1
    // With multiple watches the unrelated claim is for the same local
    // index. In mode 2 it supersedes the donor after the claim expires.
    let other: u64 = if parts == 1 { 2 } else { 1 }
    if mode == 2 || mode == 6 { assert offer_slot(dir, 100000000, 8, donor) }
    let unrelated = mode == 1 || mode == 2
    // In mode 6 the matching claim has expired but nobody replaced it.
    if mode != 6 { assert offer_slot(dir, 200000000, 8, if unrelated { other } else { donor }) }
    let since: u64 = if mode == 3 { 220000001 } else if mode == 4 { 220000000 } else { 201000000 }
    if since <= 220000000 { publish(dir, 0, width, 0, since, 0) }
    publish(dir, parts - 1, width, 1, 0, 220000000)
    let claim = dir.history.with { h => h.claim }
    assert claim == if unrelated { claim_word(200000000, other) } else { 0 }
    bump(dir, parts - 1)
    publish(dir, parts - 1, width, 1, NEVER, 0)
    if since > 220000000 { publish(dir, 0, width, 0, since, 0) }
    if mode == 5 { assert offer_slot(dir, 250000000, 10, other) }
    assert history(dir) == 10
    assert reserve_turn(dir, 0, width, 400000000, 10, true) == NEVER
    let late = !unrelated && mode != 3
    let early = reserve_turn(dir, 0, width, 450000000, 10, true)
    assert early == if late { NEVER } else { 0 }
    let moved = dir.gate.with { turn => turn.moved }
    assert moved == if mode == 5 { 250000000 } else if unrelated { 200000000 } else { 220000000 }
    if late {
        // Earliest possible notice at 925 ms idle. The grace period
        // starts at that notice, so confirmation is due at 975 ms idle.
        assert reserve_turn(dir, 0, width, since + 924999999, 10, true) == NEVER
        assert dir.gate.with { turn => turn.slot == NEVER }
        assert reserve_turn(dir, 0, width, since + 925000000, 10, true) == NEVER
        assert dir.gate.with { turn => turn.slot == 0 && turn.until == since + 975000000 }
        assert reserve_turn(dir, 0, width, since + 974999999, 10, true) == NEVER
        assert reserve_turn(dir, 0, width, since + 975000000, 10, true) == 0
    }
    finish_turn(dir, false)
}

priv fn exercise(parts: u64) {
    for mode in 0..7 {
        let group = directory(8, parts)
        defer close_directory(move group)
        group.with { dir => check(dir, parts, mode) }
    }
}

test "matching departure" {
    exercise(1)
    exercise(2)
    exercise(4)
}
"""


def program(src, *, prior=False):
    fn = test_turn.boundary.function
    with patch.object(test_turn, "CASES", ""):
        directory = test_turn.extract(src[src.index("// Slots are 0"):])
    cases = change(CASES, "place, stamp, released)", "place, stamp)") if prior else CASES
    word, = (s for s in test_storage.original("idle").splitlines() if s.startswith("priv fn claim_word("))
    return "\n".join([directory, word,
                      *(fn(src, n) for n in ("bump", "note_handover", "offer_slot", "finish_turn")),
                      cases])


class ReleaseMoveNative(unittest.TestCase):
    def test_release(self):
        old = fixture.source()
        src = release_move.room(old)
        fn = test_turn.boundary.function
        self.assertIn("publish_slot(table, place, 0, std.sys.Clock.now())", fn(src, "vacate"))
        self.assertIn("publish_in(dir, table.part, table.seats.len(), place, stamp, released)",
                      fn(src, "publish_slot"))
        code = program(src)
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for name, variant in (
                ("prior", program(old, prior=True)),
                ("any release", change(code, "if claimed_by(h.claim, part * width + place)", "if true")),
                ("local index", change(code, "claimed_by(h.claim, part * width + place)", "claimed_by(h.claim, place)")),
                ("ignore release", change(code, "if released > turn.moved", "if false")),
                ("one ns early", change(code, "now - since < 925000000", "now - since < 924999999")),
                ("overwrite newer offer", change(code, "if released > turn.moved", "if released != 0"))):
            with self.subTest(name=name):
                status, log = test_storage.native(variant)
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:check\b")
                if name == "prior":
                    line, = (n for n, s in enumerate(variant.splitlines(), 1) if "assert early ==" in s)
                    self.assertIn(f"scratch.blood:{line}", log)
