"""Closing seat decisions in the guarded clock scan, with scripted drain reads."""
import unittest

from . import test_natural_vacancy as fixture, test_quiet_table, test_storage, test_turn
from ..switch_build import change

FIELDS = """
    news: Vec<bool>,
    ending: bool = false,
    vacant: Vec<u64> = [],
    departures: u64 = 0,
    reads: u64 = 0,
    bytes: u64,
    eof: bool,
"""

CASES = """
priv struct Acceptor {}
priv struct ServerOptions {}
priv enum Job { Serve(Guest) }
priv fn send_job(listener: Acceptor, move job: Job) {
    match move job { .Serve(g) => drop_guest(move g) }
}
priv fn begin_close(listener: Acceptor, mut guest: Guest, options: ServerOptions, now: u64) {}
priv fn leave_place(listener: Acceptor, place: u64) {}

// One byte per successful read, followed by EOF or WouldBlock.
priv fn read_one(mut table: Table, place: u64) -> u64 fails { std.sys.IoError } {
    assert place == 1
    table.reads += 1
    if table.reads <= table.bytes { return 1 }
    if table.eof { return 0 }
    fail std.sys.io_of(std.os.EAGAIN, "")
}

priv fn check(table: view Table, kept: bool, reads: u64, next: u64) {
    assert table.seats[0] is .None && table.vacant[0] == 0
    assert (table.seats[1] is .Some(_)) == kept
    assert table.departures == if kept { 1 } else { 2 }
    assert table.vacant.len() == table.departures
    if !kept { assert table.vacant[1] == 1 }
    assert table.reads == reads
    assert table.next == next
    if kept { assert table.news[1] == (next == 0) }
}

priv fn scan(now: u64, news: bool, bytes: u64, eof: bool, kept: bool, reads: u64, next: u64)
        needs { std.sys.Net, std.sys.Clock } {
    let seats = Vec.new_linear<Option<Guest>>()
    for _ in 0..2 { seats.push_linear(.None) }
    let table = Table { seats: move seats, news: [false, news], bytes, eof }
    sit(mut table, Guest { place: 0, closing: true, until: 999 })
    sit(mut table, Guest { place: 1, closing: true, until: 1000 })
    look_at_clock(Acceptor {}, ServerOptions {}, mut table, now)
    check(table, kept, reads, next)
    let Table { seats: rest, .. } = move table
    rest.drain_with { move item => release(move item) }
}

test "closing scan" {
    provide { std.sys.Host } {
        // Seat 0 is due. Seat 1 keeps its own deadline unless the sweep
        // frees it or consumes its read budget and asks for another scan.
        scan(999, false, 0, true, true, 0, 1000)
        scan(999, true, 0, false, true, 1, 1000)
        scan(999, true, 1, false, true, 2, 1000)
        scan(999, true, SWEEP_READS, false, true, SWEEP_READS, 0)
        scan(999, true, 0, true, false, 1, NEVER)
        scan(999, true, 1, true, false, 2, NEVER)
        for now in 1000..1002 {
            scan(now, false, 0, false, false, 0, NEVER)
            scan(now, true, 1, false, false, 0, NEVER)
        }
    }
}
"""


def program():
    src = fixture.source()
    fn = test_turn.boundary.function
    bound, = (line for line in src.splitlines() if line.startswith("priv const SWEEP_READS:"))
    stub = change(test_quiet_table.STUB, "    candidates: u64 = 0,", FIELDS)
    sweep = change(fn(src, "sweep"), "std.sys.Net.recv_upto(guest.peer, mut discard, IO_BLOCK_BYTES)",
                   "read_one(mut table, guest.place)")
    return "\n".join([stub, bound, *(fn(src, n) for n in ("stand", "sit", "vacate", "look_at_clock")),
                      sweep, CASES])


class ReleaseClockNative(unittest.TestCase):
    def test_scan(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (
                ("if guest.until <= now { true }", "if guest.until < now { true }"),
                ("guest.closing && guest.until <= now", "guest.closing && guest.until <= now && !table.news[i]"),
                ("else if guest.closing { table.news[i] }", "else if guest.closing { false }"),
                ("if busy { table.next = 0 }", "if busy { table.next = NEVER }")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:check\b")
