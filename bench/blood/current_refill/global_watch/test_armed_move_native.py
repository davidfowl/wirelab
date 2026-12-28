"""Carry one armed return through the emitted directory and a second watch's release."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import armed_move, build, test_armed_idle as armed, test_release_move_native as move, test_storage
from ..switch_build import change

CASES = """
priv struct Acceptor {}
priv fn leave_place(listener: Acceptor, place: u64) {}

priv fn start(mut table: Table, place: u64, since: u64) {
    filled_slot(table)
    sit(mut table, Guest { place, since })
    if stand(mut table, place) is .Some(guest) {
        guest.head.push_bytes(b"G")
        sit(mut table, move guest)
    }
}

priv fn prepare(group: view std.sync.Shared<Directory>, part: u64) -> Table {
    let seats = Vec.new_linear<Option<Guest>>()
    for _ in 0..4 { seats.push_linear(.None) }
    let table = Table { group: .Some(group.share()), part, seats: move seats }
    for place in 0..4 { start(mut table, place, 100000000) }
    move table
}

priv fn finish(move table: Table) {
    let Table { group, seats, .. } = move table
    seats.drain_with { move item => release(move item) }
    if move group is .Some(g) { close_directory(move g) }
}

priv fn append(mut table: Table) -> bool {
    let .Some(guest) = stand(mut table, 1) else { return true }
    guest.head.push_bytes(b"E")
    put(mut table, move guest)
}

priv fn idle(mut table: Table, place: u64, since: u64) -> bool {
    let .Some(guest) = stand(mut table, place) else { return false }
    guest.head.clear()
    guest.since = since
    put(mut table, move guest)
}

priv fn offer(dir: view Directory, mut donor: Table) -> bool {
    let .Some(guest) = stand(mut donor, 0) else { return false }
    let won = offer_slot(dir, 200000000, 8, 4)
    guest.head.clear()
    guest.closing = true
    sit(mut donor, move guest)
    won
}

priv fn check(dir: view Directory, mut peer: Table, mut donor: Table) {
    assert snapshot(mut peer) && snapshot(mut donor)
    assert !append(mut peer)
    assert peer.awaiting_idle && peer.candidates == 0
    assert dir.a.with { slots => slots[1] == NEVER }
    // Each seat published once when accepted and once on entering service.
    assert dir.history.with { h => h.writes == 16 }
    assert offer(dir, mut donor)
    assert idle(mut peer, 0, 201000000)
    assert !idle(mut peer, 2, 202000000)
    assert !peer.awaiting_idle && donor.awaiting_idle
    assert peer.candidates == 2 && !snapshot(mut peer)
    assert dir.a.with { slots => slots[0] == 201000000 && slots[2] == 202000000 }

    // Both rooms use local index zero. Only the donor gave up its place.
    if stand(mut donor, 0) is .Some(guest) { vacate(Acceptor {}, mut donor, move guest) }
    assert donor.vacant.len() == 1 && donor.vacant[0] == 0 && !snapshot(mut donor)
    assert dir.b.with { slots => slots[0] == 0 }
    assert dir.history.with { h => h.epoch == 9 && h.claim == 0 && h.released == 220000000 }
    assert reserve_turn(dir, 0, 4, 300000000, 9, true) == NEVER
    donor.vacant.clear()
    start(mut donor, 0, 300000001)
    assert snapshot(mut donor)
    assert reserve_turn(dir, 0, 4, 400000000, 10, true) == NEVER
    assert reserve_turn(dir, 0, 4, 450000000, 10, true) == NEVER
    assert reserve_turn(dir, 0, 4, 1126000000, 10, true) == NEVER
    assert reserve_turn(dir, 0, 4, 1175999999, 10, true) == NEVER
    assert reserve_turn(dir, 0, 4, 1176000000, 10, true) == 0
    finish_turn(dir, false)
    assert peer.seats[1] is .Some(partial) && std.bytes.eq(partial.head.view_of(), b"GE")
    assert dir.a.with { slots => slots[1] == NEVER }
}

test "armed release" {
    let group = directory(8, 2)
    let peer = prepare(group, 0)
    let donor = prepare(group, 1)
    group.with { dir => check(dir, mut peer, mut donor) }
    finish(move donor)
    finish(move peer)
    close_directory(move group)
}
"""


def emitted():
    # Capture the ordinary example immediately before its first compiler call.
    class Captured(Exception):
        pass

    def run(args, **kwargs):
        if args[0] == "blood":
            raise Captured((kwargs["cwd"].parents[1] / "src/blood/room.blood").read_text())
        if args[0] != "tar":
            raise AssertionError("unexpected build step")
        return subprocess.run(args, **kwargs)

    with patch.object(build, "subprocess", wraps=subprocess) as proc:
        proc.run.side_effect = run
        try:
            armed_move.compile_host(Path("unused"))
        except Captured as caught:
            return caught.args[0]
    raise AssertionError("missing armed example")


def program(src):
    with patch.object(move, "CASES", ""):
        directory = move.program(src)
    directory = change(directory, "priv struct History {", "priv struct History {\n    writes: u64 = 0,")
    directory = change(directory, "    if stamp == 0 {\n        dir.history.with",
                       "    dir.history.with { h => h.writes += 1 }\n    if stamp == 0 {\n        dir.history.with")
    table = armed.extract(src).removesuffix(armed.quiet.WORK)
    table = table[table.index("priv linear struct Guest"):]
    table = change(table, "until: u64 = 500,", "until: u64 = 9000000000,")
    table = change(table, "group: Option<u64> = .Some(1),", """group: Option<std.sync.Shared<Directory>>,
    part: u64,
    departures: u64 = 0,""")
    table = change(table, "priv fn publish_slot(table: view Table, place: u64, stamp: u64) {}",
                   armed.FN(src, "publish_slot"))
    vacate = change(armed.FN(src, "vacate"), " needs { std.sys.Net, std.sys.Clock }", "")
    vacate = change(vacate, "std.sys.Clock.now()", "220000000")
    return "\n".join([directory, table, armed.FN(src, "filled_slot"), vacate, CASES])


class ArmedMoveNative(unittest.TestCase):
    def test_composition(self):
        code = program(emitted())
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (
                ("if guest.head.len() == 0 { publish_slot(table, place, stamp", "if true { publish_slot(table, place, stamp"),
                ("if guest.head.len() == 0 { publish_slot(table, place, NEVER", "if true { publish_slot(table, place, NEVER"),
                ('guest.head.push_bytes(b"E")', 'guest.head.push_bytes(b"G")'),
                ("resumed || early", "early"),
                ("if resumed { table.awaiting_idle = false }", ""),
                ("publish_slot(table, place, 0, 220000000)", "publish_slot(table, place, 0, 0)"),
                ("if released > turn.moved", "if false")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:check\b")
