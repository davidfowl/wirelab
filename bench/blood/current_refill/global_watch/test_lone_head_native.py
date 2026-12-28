"""Drive the emitted watch loop with synthetic poll reports and a real job channel."""
from pathlib import Path
import subprocess
import unittest

from . import lone_head, test_storage, test_turn
from ..switch_build import change

TYPES = """
priv struct ServerOptions {}
priv struct Shutdown {}
priv enum ExchangeOutcome { Done }
@derive(Copy)
priv struct Case {
    reports: u64, remaining: u64, used: u64, bytes: u64,
    large: bool, closing: bool, pending: bool, cost: u64,
}
priv linear struct Guest {
    place: u64, used: u64 = 0, head: std.bytes.Bytes = std.bytes.Bytes.new(),
    large: bool = false, closing: bool = false, upload: Option<u64> = .None,
}
priv linear struct Watch { due: Vec<Guest>, events: Vec<u64> = [], sample: Case }
priv struct Room {
    ready: std.sync.Channel<Job>,
    aside: std.sync.Mutex<Option<Watch>>,
    free: std.sync.Atomic<i64>,
    cost: std.sync.Atomic<u64>,
    since: std.sync.Atomic<u64>,
    asleep: std.sync.Atomic<bool>,
    dog: std.sync.Mutex<Option<std.sys.Waker>>,
}
priv struct Acceptor { room: Room }
priv fn drop_guest(move guest: Guest) { let Guest { .. } = move guest }
priv fn drop_watch(move watch: Watch) {
    let Watch { due, .. } = move watch
    due.drain_with { move guest => drop_guest(move guest) }
}
priv fn close_watch(listener: Acceptor, move watch: Watch) { drop_watch(move watch) }
priv fn let_go(mut state: Watch, mut guest: Guest) {}
priv fn accept_clients(listener: Acceptor, options: ServerOptions, mut state: Watch) {}

priv fn fill(mut state: Watch) {
    let s = state.sample
    for _ in 0..s.remaining { state.due.push_linear(Guest { place: 1 }) }
    let guest = Guest { place: 0, used: s.used, large: s.large, closing: s.closing }
    if s.pending { guest.upload = .Some(1) }
    for _ in 0..s.bytes { guest.head.push_byte(71) }
    state.due.push_linear(move guest)
}
priv fn keep_watch(listener: Acceptor, options: ServerOptions, control: Shutdown, mut state: Watch) -> bool {
    for _ in 0..state.sample.reports { state.events.push(1) }
    true
}
priv fn welcome(listener: Acceptor, mut state: Watch, most: u64) -> bool {
    // A fast poll can collect a batch before service cost changes.
    assert most > state.sample.remaining
    listener.room.cost.store(state.sample.cost, .Relaxed)
    fill(mut state)
    state.events.clear()
    false
}
"""

PROBE = """
priv fn looked(listener: Acceptor) -> bool needs { std.sys.Net } {
    match move listener.room.ready.try_recv() {
        .Ok(.Look) => true,
        .Ok(job) => { drop_job(move job); assert false; false },
        .Err(_) => false,
    }
}
priv fn check(listener: Acceptor, s: Case, free: i64, send: bool, skip: bool) needs { std.sys.Net } {
    let state = Watch { due: Vec.new_linear<Guest>(), sample: s }
    // Already due at entry means no report from this invocation.
    if s.reports == 0 { fill(mut state) }
    let step = with_watch(listener, ServerOptions {}, Shutdown {}, move state)
    let served = match move step {
        .Serve(guest) => {
            let ok = guest.place == 0 && guest.used == s.used && guest.head.len() == s.bytes &&
                guest.large == s.large && guest.closing == s.closing && (guest.upload is .Some(_)) == s.pending
            drop_guest(move guest)
            ok
        },
        .Report(_) => false,
        .Again => false,
        .Stop => false,
    }
    assert served
    assert listener.room.since.load(.SeqCst) == 9000
    assert listener.room.free.load(.SeqCst) == if send { free - 1 } else { free }
    assert looked(listener) == send
    assert !looked(listener)
    if skip {
        // A delayed worker still leaves the watchdog a usable stamp.
        assert offer_watch(listener, 9000, 9000 + WATCH_NS)
        assert looked(listener)
        assert listener.room.free.load(.SeqCst) == free - 1
    }
    let held = take_up(listener)
    let intact = if move held is .Some(watch) {
        let ok = watch.due.len() == s.remaining
        drop_watch(move watch)
        ok
    } else { false }
    assert intact && listener.room.since.load(.SeqCst) == 0
    assert !offer_watch(listener, 9000, 9000 + WATCH_NS)
    assert !looked(listener)
}

priv fn exercise(s: Case, free: i64, send: bool, skip: bool) needs { std.sys.Net } {
    let listener = Acceptor { room: Room {
        ready: std.sync.Channel.new<Job>(2),
        aside: std.sync.Mutex.new<Option<Watch>>(.None),
        since: std.sync.Atomic.new<u64>(0),
        cost: std.sync.Atomic.new<u64>(if s.remaining == 0 { s.cost } else { 0 }),
        asleep: std.sync.Atomic.new<bool>(false),
        free: std.sync.Atomic.new<i64>(free),
        dog: std.sync.Mutex.new<Option<std.sys.Waker>>(.None),
    } }
    check(listener, s, free, send, skip)
    let Acceptor { room } = move listener
    let Room { ready, aside, dog, .. } = move room
    release_wake(std.sync.Mutex.into_inner(move dog))
    let left = std.sync.Mutex.into_inner(move aside)
    if move left is .Some(watch) { drop_watch(move watch) }
    std.sync.Channel.close_drain(move ready) { move job => drop_job(move job) }
}
"""


def vectors():
    # A remaining guest with only one fresh report is a predicate boundary,
    # not a schedule produced by the scripted welcome.
    rows = [(0, 0, 1, 1, 0, 0, 0, 50001, 1),
            (2, 0, 1, 1, 0, 0, 0, 50001, 1),
            (2, 1, 1, 1, 0, 0, 0, 50001, 2),
            (1, 0, 0, 1, 0, 0, 0, 50001, 1),
            (1, 0, 1, 1, 1, 0, 0, 50001, 2),
            (1, 0, 1, 1, 0, 1, 0, 50001, 1),
            (1, 0, 1, 1, 0, 0, 1, 50001, 1),
            (1, 0, 40, 512, 0, 0, 0, 50001, 2)]
    rows += [(1, 0, 1, n, 0, 0, 0, cost, free)
             for n in (0, 1) for cost in (49999, 50000, 50001) for free in (-1, 0, 1, 2)]
    args = [",".join(map(str, (*r[:-1], int(r[-1] > 0)))) for r in rows]
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      Path(__file__).with_name("LoneHead.lean"), *args],
                                     text=True, timeout=60)
    for row, action in zip(rows, result.splitlines(), strict=True):
        if action not in ("send", "skip", "none"):
            raise ValueError(action)
        r, n, used, size, large, closing, pending, cost, free = row
        yield (f"exercise(Case {{ reports: {r}, remaining: {n}, used: {used}, bytes: {size}, "
               f"large: {bool(large)}, closing: {bool(closing)}, pending: {bool(pending)}, cost: {cost} }}, "
               f"{free}, {action == 'send'}, {action == 'skip'})").replace("True", "true").replace("False", "false")


def program():
    room = test_storage.original("room")
    workers = lone_head.workers(test_storage.original("shutdown"))
    fn = test_turn.boundary.function
    watch = change(fn(workers, "with_watch"), "std.sys.Net, std.sys.Clock, std.sys.Poll, PeerAddress", "std.sys.Net")
    watch = change(watch, "std.tasks.scope_cancelled() || ", "").replace("std.sys.Clock.now()", "9000")
    constants = [s for s in room.splitlines() if s.startswith(("priv const NEVER:", "priv const WATCH_NS:",
                                                              "priv const QUICK_NS:"))]
    return "\n".join([TYPES, *constants, room[room.index("priv enum Job {"):room.index("priv struct Room {")],
                      workers[workers.index("priv enum Step {"):workers.index("priv fn with_watch")],
                      *(fn(room, n) for n in ("drop_job", "send_job", "pop_due", "set_aside", "take_up", "offer_watch")),
                      *(fn(workers, n) for n in ("take_job", "release_wake", "lone_head")), watch, PROBE,
                      'test "lone pop" {', '    assert !lone_head(1, 1, 1, 1, false, false, false)',
                      '    provide { std.sys.Host } {', *("        " + v for v in vectors()), "    }", "}"])


class LoneHeadNative(unittest.TestCase):
    def test_pop(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        publication = "set_aside(listener, move state, 9000)\n                " + lone_head.OFFER
        for old, new, at in (
                (lone_head.OFFER + " && !skip", lone_head.OFFER, "check"),
                ("reports == 1", "reports <= 1", "check"),
                ("remaining == 0 && used", "used", "lone pop"),
                ("&& !closing && !pending", "&& !closing", "check"),
                ("cost.load(.Relaxed) <= QUICK_NS", "cost.load(.Relaxed) < QUICK_NS", "check"),
                (lone_head.OFFER, lone_head.OFFER.replace("> 0", ">= 0"), "check"),
                (publication, publication.replace("9000", "0"), "check")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, rf"(?:assertion_failed|assert failed) in wire:{at}\b")
