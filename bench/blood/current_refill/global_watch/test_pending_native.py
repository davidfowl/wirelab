"""Exercise the slow-hint reservation with real atomics and a one-place channel."""
from itertools import product
from pathlib import Path
import subprocess
import unittest

from . import pending_look, test_storage, test_turn
from ..switch_build import change

HERE = Path(__file__).parent
TYPES = """
priv linear struct Guest { place: u64 }
priv enum ExchangeOutcome { Done }
priv struct Room {
    ready: std.sync.Channel<Job>,
    free: std.sync.Atomic<i64>,
    guarding: std.sync.Atomic<bool>,
    PENDING_FIELD
}
priv struct Acceptor { room: Room }

priv fn drop_guest(move guest: Guest) {
    let Guest { .. } = move guest
}

// No watchdog in this sequential fixture.
priv fn ring(_room: view Room) {}
"""

PROBE = """
priv fn again(move step: Step) -> bool {
    match move step {
        .Again => true,
        .Serve(guest) => { drop_guest(move guest); false },
        .Report(_) => false,
        .Stop => false,
    }
}

priv fn finish(move listener: Acceptor) needs { std.sys.Net } {
    let Acceptor { room } = move listener
    let Room { ready, .. } = move room
    std.sync.Channel.close_drain(move ready) { move item => drop_job(move item) }
}

priv fn prepare(free: i64, pending: bool, outcome: u64, expected: i64, bit: bool) needs { std.sys.Net } {
    // A pending bit can precede publication. For Full, an unrelated Look
    // already occupies the only place. Include its debit in the initial state.
    let listener = Acceptor { room: Room {
        ready: std.sync.Channel.new<Job>(1),
        free: std.sync.Atomic.new<i64>(if outcome == 1 { free + 1 } else { free }),
        guarding: std.sync.Atomic.new<bool>(false),
    } }
    probe(listener, free, pending, outcome, expected, bit)
    finish(move listener)
}

priv fn probe(listener: Acceptor, free: i64, pending: bool, outcome: u64, expected: i64, bit: bool) needs { std.sys.Net } {
    assert !listener.room.pending_look.load(.SeqCst)
    if pending { listener.room.pending_look.store(true, .SeqCst) }
    if outcome == 1 { send_job(listener, .Look) }
    if outcome == 2 { std.sync.Channel.close(listener.room.ready) }
    assert listener.room.free.load(.SeqCst) == free

    let result = offer_slow(listener, .Nudge)
    let status: u64 = if pending { 4 } else if outcome == 1 { 2 } else if outcome == 2 { 3 } else { 1 }
    assert result == status
    let counted: i64 = 0
    if result == 1 {
        // Suppress a second actual offer while the first is in the channel.
        assert offer_slow(listener, .Nudge) == 4
        assert listener.room.free.load(.SeqCst) == free - 1
        if outcome == 3 { assert again(take_job(listener)) }
        if outcome == 4 {
            // Lean counts the waiter already. This sequential fixture runs
            // its registration (+1) after the send, just before recv.
            assert again(without_watch(listener))
            counted = 1
        }
    }
    assert listener.room.free.load(.SeqCst) == expected + counted
    assert listener.room.pending_look.load(.SeqCst) == bit

    if outcome == 1 {
        // The untagged wake must leave even a held reservation intact.
        assert again(take_job(listener))
        assert listener.room.free.load(.SeqCst) == free + 1
        assert listener.room.pending_look.load(.SeqCst) == bit
        send_job(listener, .Look)
        assert again(without_watch(listener))
        assert listener.room.free.load(.SeqCst) == free + 1
        assert listener.room.pending_look.load(.SeqCst) == bit
    }
    let queued = match move listener.room.ready.try_recv() {
        .Ok(.Nudge) => true,
        .Ok(job) => { drop_job(move job); false },
        .Err(_) => false,
    }
    assert queued == (outcome == 0 && !pending)
}
"""


def program():
    room = pending_look.room(test_storage.original("room"), False)
    workers = pending_look.workers(test_storage.original("shutdown"), False)
    field, = (s.strip() for s in room.splitlines() if s.startswith("    pending_look:"))
    fn = test_turn.boundary.function
    lines = [TYPES.replace("PENDING_FIELD", field),
             room[room.index("priv enum Job {"):room.index("priv struct Room {")],
             workers[workers.index("priv enum Step {"):workers.index("priv fn with_watch")],
             *(fn(room, name) for name in ("drop_job", "send_job", "send_tagged", "offer_slow")),
             fn(workers, "take_job"), fn(workers, "without_watch"), PROBE,
             'test "pending hint" {', "    provide { std.sys.Host } {"]
    cases = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "PendingLook.lean"],
                                    text=True, timeout=60).splitlines()
    for inputs, row in zip(product((0, 1, 2, 4), (0, 1), range(5)), cases, strict=True):
        free, pending, outcome, after, bit = map(int, row.split())
        if (free, pending, outcome) != inputs or bit not in (0, 1):
            raise ValueError("unexpected Lean vector")
        lines.append(f"        prepare({free}, {str(bool(pending)).lower()}, {outcome}, "
                     f"{after}, {str(bool(bit)).lower()})")
    return "\n".join([*lines, "    }", "}"])


class PendingNative(unittest.TestCase):
    def test_channel(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        clear = pending_look.CLEAR
        for old, new in (("if status != 1", "if status == 3"),
                         ("if status != 1", "if status == 2"),
                         ("if listener.room.pending_look.swap(true, .SeqCst)",
                          "if listener.room.pending_look.swap(true, .SeqCst) && false"),
                         (".Nudge => { " + clear + " },", ".Nudge => {},"),
                         (clear + "\n            .Again", ".Again"),
                         (".Ok(.Look) => .Again,", ".Ok(.Look) => { " + clear + "; .Again },")):
            with self.subTest(old=old, new=new):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:probe\b")
