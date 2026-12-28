"""Drive the candidate watch with Lean vectors, a fake clock and scripted accepts."""
from itertools import product
from pathlib import Path
import subprocess
import unittest

from . import test_natural_vacancy as fixture, test_storage, test_turn, vacant_probe
from ..switch_build import change

TYPES = """
priv const NEVER: u64 = 18446744073709551615
priv struct ServerOptions { accept_retry_ms: u64 = 2 }
pub struct Shutdown { retire: std.sync.WaitFlag, stopping: bool }
pub fn Shutdown.is_stopping(control: view Shutdown) -> bool { control.stopping }
priv struct Table {
    vacant: Vec<u64> = [],
    next: u64 = 9000000,
    ahead: bool,
    group: Option<std.sync.Shared<bool>>,
}
priv struct Room {
    table: std.sync.Mutex<Table>,
    handed: std.sync.WaitFlag,
    waiting: std.sync.Atomic<bool>,
}
priv struct Acceptor { room: Room, open: std.sync.Atomic<u64>, connections: u64 = 2 }
priv enum Outcome { Empty, Fill, Retry, RelistenError }
priv struct Watch {
    FIELDS
    now: u64 = 1000000,
    outcome: Outcome = .Empty,
    probes: u64 = 0,
    attempts: u64 = 0,
    pressure: u64 = 0,
    waited: u64 = NEVER,
}
priv fn ahead(table: view Table) -> bool { table.ahead }
priv fn may_take(allowed: view bool) -> bool { allowed }
priv fn hand_back(listener: Acceptor) { listener.room.handed.notify_all() }
priv fn gather_strays(listener: Acceptor, options: ServerOptions, mut state: Watch) {}
priv fn check_clock(listener: Acceptor, options: ServerOptions, stopping: bool, now: u64) -> (u64, bool) {
    assert listener.room.waiting.load(.SeqCst)
    listener.room.table.with { table => (table.next, table.vacant.len() == 0) }
}
priv fn unlisten(listener: Acceptor, mut state: Watch) { state.listening = false }
priv fn relisten(listener: Acceptor, mut state: Watch) fails { std.sys.IoError } {
    if state.outcome is .RelistenError { fail std.sys.io_of(std.os.EIO, "") }
    state.listening = true
}
priv fn make_room(listener: Acceptor, options: ServerOptions, control: view Shutdown, mut state: Watch, now: u64) {
    state.pressure += 1
    state.crowd = now + 500
}
priv fn accept_some(listener: Acceptor, options: ServerOptions, mut state: Watch, count: u64) {
    assert count == 1 && !state.deferred
    state.probes += 1
    GUARD
    state.attempts += 1
    state.now += 20
    if state.outcome is .Fill {
        let _ = listener.open.fetch_add(1, .SeqCst)
        listener.room.table.with { table => table.next = 1000050 }
    } else {
        if state.outcome is .Retry { state.rearm = state.now + options.accept_retry_ms * 1000000 }
        listener.room.table.with { table => table.vacant.push(place) }
    }
}
"""

CASES = """
priv fn setup(full: bool, leading: bool, allowed: bool) -> Acceptor {
    let table = Table { ahead: leading, group: .Some(std.sync.Shared.new(allowed)) }
    if !full { table.vacant.push(1) }
    Acceptor { open: std.sync.Atomic.new<u64>(if full { 2 } else { 1 }), room: Room {
        table: std.sync.Mutex.new<Table>(move table),
        handed: std.sync.WaitFlag.new(), waiting: std.sync.Atomic.new<bool>(false),
    } }
}

priv fn finish(move listener: Acceptor) {
    let Acceptor { room, .. } = move listener
    let Room { table, .. } = move room
    let Table { group, .. } = std.sync.Mutex.into_inner(move table)
    if move group is .Some(g) { std.sync.Shared.release(move g) }
}

priv fn prepare(was: bool, full: bool, handed: bool, retire: bool, stop: bool, rearm: u64,
             deferred: bool, leading: bool, expected: bool) {
    let listener = setup(full, leading, true)
    gate(listener, was, full, handed, retire, stop, rearm, deferred, expected)
    finish(move listener)
}

priv fn gate(listener: Acceptor, was: bool, full: bool, handed: bool, retire: bool,
             stop: bool, rearm: u64, deferred: bool, expected: bool) {
    let control = Shutdown { retire: std.sync.WaitFlag.new(), stopping: stop }
    if handed { hand_back(listener) }
    if retire { control.retire.notify_all() }
    let state = Watch { was_full: was, deferred, rearm }
    assert keep_watch(listener, ServerOptions {}, control, mut state)
    assert state.probes == if expected { 1 } else { 0 }
    assert state.attempts == state.probes
    assert state.deferred == (deferred && !expected)
    assert state.pressure == if full { 1 } else { 0 }
    assert state.was_full == full
    assert state.listening == (!full && !handed && !retire && rearm <= state.now)
    assert !listener.room.waiting.load(.SeqCst)
}

priv fn scenario(move outcome: Outcome, allowed: bool) {
    let listener = setup(true, false, allowed)
    turns(listener, move outcome, allowed)
    finish(move listener)
}

priv fn turns(listener: Acceptor, move outcome: Outcome, allowed: bool) {
    let control = Shutdown { retire: std.sync.WaitFlag.new(), stopping: false }
    let state = Watch { outcome: move outcome, crowd: 5000000 }
    let options = ServerOptions {}
    assert !state.was_full
    assert keep_watch(listener, options, control, mut state)
    assert state.was_full && !state.listening && state.waited == 4000000
    listener.room.table.with { table => table.vacant.push(1) }
    listener.open.store(1, .SeqCst)
    assert keep_watch(listener, options, control, mut state)
    assert state.probes == 1 && state.pressure == 0
    assert state.attempts == if allowed { 1 } else { 0 }
    if state.outcome is .Fill {
        // New deadline of 1000050, observed after the 20 ns accept.
        assert state.was_full && !state.listening
        assert state.waited == 30
    } else {
        assert !state.was_full
        assert listener.room.table.with { table => table.vacant.len() == 1 }
        if state.outcome is .Empty {
            assert state.listening && state.waited == 9000000 - state.now
        } else {
            assert !state.listening && state.waited == 2000000
            assert state.rearm == state.now + 2000000
            state.now = state.rearm
            state.outcome = .Empty
        }
        assert keep_watch(listener, options, control, mut state)
        assert state.listening && state.probes == 1
    }
    // The last departure during retirement ends the watch before polling.
    listener.room.table.with { table =>
        if table.vacant.len() == 0 { table.vacant.push(1) }
        table.vacant.push(0)
    }
    listener.open.store(0, .SeqCst)
    control.retire.notify_all()
    state.waited = 0
    assert !keep_watch(listener, options, control, mut state)
    assert state.probes == 1 && state.waited == 0
    assert !listener.room.waiting.load(.SeqCst)
}

test "vacancy" {
    scenario(.Empty, false)
    scenario(.Empty, true)
    scenario(.Fill, true)
    scenario(.Retry, true)
    scenario(.RelistenError, true)
    VECTORS
}
"""


def vectors():
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                    Path(__file__).with_name("VacantProbe.lean")],
                                   timeout=60, text=True).splitlines()
    bits = (0, 1)
    inputs = product(*([bits] * 5), (999999, 1000000, 1000001), (1000000,), bits, bits)
    for expected, row in zip(inputs, rows, strict=True):
        *values, probe = map(int, row.split())
        if tuple(values) != expected or probe not in bits:
            raise ValueError("unexpected Lean vector")
        args = [str(bool(x)).lower() for x in values[:5]] + [str(values[5])]
        args.extend(str(bool(x)).lower() for x in [*values[7:], probe])
        yield "prepare(" + ", ".join(args) + ")"


def program():
    src = vacant_probe.room(fixture.source())
    fn = test_turn.boundary.function
    watch = src.split("struct Watch {")[1].split("}")[0].splitlines()
    fields = [next(line.strip() for line in watch if line.startswith("    " + name + ":"))
              for name in ("listening", "rearm", "deferred", "was_full", "crowd")]
    accept = fn(src, "accept_some")
    guard = accept[accept.index("let free:"):accept.index("let accepted =")]
    keep = change(fn(src, "keep_watch"), " needs { std.sys.Net, std.sys.Poll, std.sys.Clock, PeerAddress }", "")
    keep = keep.replace("std.sys.Clock.now()", "state.now")
    keep = change(keep, "let _ = std.sys.Poll.wait(mut state.poll, mut state.events, wait) ?? 0",
                  "state.waited = if wait is .Some(ns) { ns } else { NEVER }")
    return "\n".join([TYPES.replace("FIELDS", "\n    ".join(fields)).replace("GUARD", guard),
                      fn(test_storage.original("idle"), "is_full"), keep,
                      CASES.replace("VECTORS", "\n    ".join(vectors()))])


class VacantProbeNative(unittest.TestCase):
    def test_watch(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new, failure in (
                ("if state.was_full &&", "if", "turns"),
                ("!control.is_stopping() &&", "", "gate"),
                ("now >= state.rearm &&", "now > state.rearm &&", "gate"),
                ("state.deferred ||", "false ||", "gate"),
                ("state.was_full = crowded", "state.was_full = full", "turns"),
                ("!(group.with { dir => may_take(dir) })", "false", "turns"),
                ("next = listener.room.table.with { table => table.next }\n        now = state.now\n    } else if full",
                 "now = state.now\n    } else if full", "turns")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, rf"(?:assertion_failed|assert failed) in wire:{failure}\b")
