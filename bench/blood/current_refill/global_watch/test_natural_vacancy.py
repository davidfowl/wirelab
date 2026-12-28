"""Insert a second watch's vacancy at the original final poll boundary."""
from pathlib import Path
import subprocess
from unittest.mock import patch
import unittest

from . import balance, build, natural_vacancy as nv, reservation, test_storage, test_turn
from ..switch_build import change

TYPES = """
priv struct Acceptor {}
priv linear struct Guest {
    place: u64,
    peer: std.os.Fd,
    until: u64 = 9000000000,
    since: u64 = 10000000,
    head: std.bytes.Bytes = std.bytes.Bytes.new(),
    closing: bool = false,
    upload: Option<u64> = .None,
}
priv struct Table {
    group: Option<std.sync.Shared<Directory>>,
    mode: u64,
    part: u64 = 0,
    seats: Vec<Option<Guest>>,
    next: u64 = NEVER,
    vacant: Vec<u64> = [],
    departures: u64 = 0,
}
priv fn drop_guest(move guest: Guest) needs { std.sys.Net } {
    let Guest { peer, .. } = move guest
    std.sys.Net.close(move peer) ?? ()
}
priv fn leave_place(listener: Acceptor, place: u64) {}
"""

INJECT = """
    let reported = ready_now(guest.peer)
    if table.group is .Some(group) {
        group.with { dir =>
            if table.mode == 1 { dir.b.with { slots => slots[0] = 0 } }
            if table.mode == 2 { publish_in(dir, 1, 1, 0, 0) }
        }
    }
    if reported { return .Some(move guest) }"""

CASE = """
priv fn release(move table: Table) needs { std.sys.Net } {
    let Table { group, seats, .. } = move table
    seats.drain_with { move item =>
        if move item is .Some(guest) { drop_guest(move guest) }
    }
    if move group is .Some(g) { close_directory(move g) }
}

priv fn begin(dir: view Directory) {
    bump(dir, 0)
    bump(dir, 1)
    publish_in(dir, 1, 1, 0, 20000000)
    assert reserve_turn(dir, 0, 1, 200000000, 2, true) == NEVER
    assert reserve_turn(dir, 0, 1, 250000000, 2, true) == 0
    assert !may_take(dir)
}

priv fn check_case(mode: u64, returning: bool, held: bool, available: bool, sent: bool, dispatched: bool, freed: bool, departures: u64, seat: u64, mirror: u64, deadline: u64) {
    assert held && available && sent
    assert dispatched == returning
    assert freed == (!returning && mode == 0)
    assert departures == if freed { 1 } else { 0 }
    assert seat == if !returning && !freed { 10000000 } else { 0 }
    assert mirror == if returning { NEVER } else { seat }
    assert deadline == 9000000000
}

priv fn exercise(mode: u64, returning: bool) needs { std.sys.Net, std.sys.Poll, std.sys.Clock } fails { std.sys.IoError } {
    let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
    defer { std.sys.Net.close(move fd) ?? () }
    let port = std.sys.Net.local_port(fd) ?? 0
    let client = std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None)?
    defer { std.sys.Net.close(move client) ?? () }
    let sent = !returning || (std.sys.Net.send_vectored2(client, b"G", b"") ?? 0) == 1
    let peer = std.sys.Net.accept_nonblocking(fd)?
    let group = directory(2, 2)
    defer close_directory(move group)
    let seats = Vec.new_linear<Option<Guest>>()
    seats.push_linear(.None)
    let table = Table { group: .Some(group.share()), seats: move seats, mode }
    sit(mut table, Guest { place: 0, peer: move peer })
    group.with { dir => begin(dir) }
    let next = give_up(Acceptor {}, mut table, 0)
    let dispatched = false
    if move next is .Some(guest) {
        dispatched = ready_now(guest.peer)
        drop_guest(move guest)
    }
    let freed = table.vacant.len() == 1
    let departures = table.departures
    let deadline = table.next
    let seat = if table.seats[0] is .Some(g) { g.since } else { 0 }
    let mirror = group.with { dir => dir.a.with { slots => slots[0] } }
    let held = group.with { dir => !may_take(dir) }
    group.with { dir => finish_turn(dir, freed) }
    release(move table)
    let available = group.with { dir => may_take(dir) }
    check_case(mode, returning, held, available, sent, dispatched, freed, departures, seat, mirror, deadline)
}

test "rival" {
    provide { std.sys.Host } {
        for mode in 0..3 {
            exercise(mode, false)?
            exercise(mode, true)?
        }
    }
}
"""


def source():
    return reservation.guard(balance.balance(build.candidate(test_storage.original("room"))))


def program(src):
    fn = test_turn.boundary.function
    with patch.object(test_turn, "CASES", ""):
        directory = test_turn.extract(src[src.index("// Slots are 0"):])
    give = change(fn(src, "give_up"), nv.AFTER_POLL, INJECT)
    return "\n".join([directory, TYPES, *(fn(src, name) for name in (
        "publish_slot", "finish_turn", "may_take", "bump", "ready_now", "sit", "stand", "vacate")),
        give, CASE])


class Vacancy(unittest.TestCase):
    def test_socket(self):
        prior = source()
        candidate = nv.protect(prior)
        status, log = test_storage.native(program(candidate))
        self.assertEqual(status, 0, log)
        for variant in (prior, change(candidate, "choose(dir, 0, 0).full", "history(dir) == 2"),
                        change(candidate, nv.AFTER_POLL + nv.RESTORE, nv.RESTORE + "\n" + nv.AFTER_POLL)):
            status, log = test_storage.native(program(variant))
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_case", log)

    def test_positions(self):
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("NaturalVacancy.lean")], text=True)
        checks = []
        for line in rows.splitlines():
            rooms, hole, full = line.split()
            checks.append(f"    check_slots({rooms}, {hole}, {full})")
        self.assertEqual(len(checks), 17)
        src = source()
        with patch.object(test_turn, "CASES", ""):
            code = test_turn.extract(src[src.index("// Slots are 0"):])
        code += """
priv fn check_slots(rooms: u64, hole: u64, expected: bool) {
    let group = directory(2 * rooms, rooms)
    defer close_directory(move group)
    group.with { dir =>
        for i in 0..(2 * rooms) {
            if i != hole { publish_in(dir, i / 2, 2, i % 2, i + 1) }
        }
        assert choose(dir, 0, 0).full == expected
    }
}

test "slots" {
""" + "\n".join(checks) + "\n}\n"
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        status, log = test_storage.native(change(code, "pick.full = false", "pick.full = true"))
        self.assertEqual(status, 1, log)
        self.assertIn("wire:check_slots", log)
