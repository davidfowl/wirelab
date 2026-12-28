"""Hold one guest across a second receiver's entire turn using actual Blood helpers."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import unittest

from . import (floating, four_guests, shared_guest, test_fanout, test_four_guests,
               test_storage, test_turn)
from ..switch_build import change

HERE = Path(__file__).parent
FIXTURE = """
priv struct Acceptor { room: u64 }
priv struct ServerOptions {}
priv struct Shutdown {}
priv struct Probe {
    first: std.sync.Latch,
    release: std.sync.Latch,
    seen: std.sync.Atomic<u64>,
    failed: std.sync.Atomic<u64>,
}

priv fn visit_guest(listener: Acceptor, options: ServerOptions, app: Probe, control: Shutdown, budget: std.sync.Semaphore, move guest: Guest) {
    let Guest { place } = move guest
    if listener.room != 0 || place < 4 || place > 7 { app.failed.store(1, .SeqCst) }
    if place == 7 {
        app.first.count_down()
        if !app.release.wait_timeout(std.time.millis(3000)) { app.failed.store(1, .SeqCst) }
    }
    let bit: u64 = if place == 7 { 8 } else if place == 6 { 4 } else if place == 5 { 2 } else { 1 }
    let _ = app.seen.fetch_add(bit, .SeqCst)
}
"""


def source(shared):
    if not shared:
        return four_guests.workers(test_fanout.source())
    return shared_guest.workers(floating.workers(test_storage.original("shutdown")))


def common(src, shared):
    fn = test_turn.boundary.function
    fields, = [s for s in src.splitlines() if s.startswith("priv linear struct Transfer")]
    code = [test_four_guests.TYPES, fields, fn(test_storage.original("room"), "pop_due")]
    if not shared:
        code.append(fn(src, "take_four"))
    code.extend(fn(src, name) for name in ("restore_guest", "discard_transfer", "offers", "fan"))
    return code


def stalled(shared):
    src = source(shared)
    lines = common(src, shared) + [FIXTURE]
    start = "priv fn helper<" if shared else "priv fn help_here<"
    stop = "priv fn with_hints(" if shared else "priv fn section("
    if not shared:
        lines.append("priv fn borrow_ready(listener: Acceptor) -> Option<Guest> { .None }")
    helpers = src[src.index(start):src.index(stop, src.index(start))]
    lines.append(helpers.replace("<H: ?Discard + Handler + std.Shareable>", "").replace("app: H", "app: Probe"))
    lines.append("""test "available tail" {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let state = Watch { due: Vec.new_linear<Guest>() }
        for place in 1..8 { state.due.push_linear(Guest { place }) }
        let app = Probe { first: std.sync.Latch.new(1), release: std.sync.Latch.new(1),
            seen: std.sync.Atomic.new<u64>(0), failed: std.sync.Atomic.new<u64>(0) }
        let budget = std.sync.Semaphore.new(4)""")
    for i, room in enumerate("abcd"):
        lines.append(f"        let {room} = Acceptor {{ room: {i} }}")
    count = 1 if shared else 4
    for i in range(count):
        lines.append(f"        let box{i} = std.sync.Channel.new<Transfer>({4 if shared else 1})")
    boxes = "box0" if shared else test_fanout.channels(src, 0)
    lines.append(f"        fan(mut state, {boxes}, 0, offers(8))")
    for i in range(count):
        lines.append(f"        std.sync.Channel.close(box{i})")
    lines.append("""        assert state.due.len() == 3
        scope {
            let h = fork { helper(a, b, c, d, ServerOptions {}, app, Shutdown {}, budget, box0) }
            let began = app.first.wait_timeout(std.time.millis(1000))
            helper(a, b, c, d, ServerOptions {}, app, Shutdown {}, budget, BOX)
            let before = app.seen.load(.SeqCst)
            app.release.count_down()
            std.tasks.Task.join_ok(move h)
            assert began && app.failed.load(.SeqCst) == 0
            assert app.seen.load(.SeqCst) == 15
            assert before == 7
        }""".replace("BOX", "box0" if shared else "box1"))
    for i in range(count):
        lines.append(f"        std.sync.Channel.close_drain(move box{i}) {{ move item => discard_transfer(move item) }}")
    lines.append("""        let Watch { due } = move state
        due.drain_with { move guest => drop_guest(move guest) }
    }
}""")
    return "\n".join(lines)


class Shared(unittest.TestCase):
    def test_stalled(self):
        for shared in (True, False):
            code = stalled(shared)
            status, log = test_storage.native(code)
            self.assertEqual(status, 0 if shared else 1, log)
            if not shared:
                self.assertIn("assert failed in wire:available tail", log)
                line, = [n for n, text in enumerate(code.splitlines(), 1) if "assert before == 7" in text]
                self.assertIn(f"scratch.blood:{line}", log)
                status, log = test_storage.native(change(code, "assert before == 7", "assert before == 0"))
                self.assertEqual(status, 0, log)

    def test_capacity(self):
        src = source(True)
        self.assertIn("let hints = std.sync.Channel.new<Transfer>(4)", src)
        lines = common(src, True)
        lines.append("""
priv fn probe(ready: u64, capacity: u64, closed: bool, accepted: u64, left: u64) -> bool needs { std.sys.Net } {
    let state = Watch { due: Vec.new_linear<Guest>() }
    for place in 1..ready { state.due.push_linear(Guest { place }) }
    let hints = std.sync.Channel.new<Transfer>(capacity)
    if closed { std.sync.Channel.close(hints) }
    fan(mut state, hints, 3, offers(ready))
    let good = state.due.len() == left
    for i in 0..state.due.len() { if state.due[i].place != i + 1 { good = false } }
    let Watch { due } = move state
    due.drain_with { move guest => drop_guest(move guest) }
    let got: u64 = 0
    while true {
        let .Ok(item) = hints.try_recv() else { break }
        let Transfer { part, guest } = move item
        let Guest { place } = move guest
        got += 1
        if part != 3 || place + got != ready { good = false }
    }
    std.sync.Channel.close_drain(move hints) { move item => discard_transfer(move item) }
    good && got == accepted
}

test "shared capacity" {
    provide { std.sys.Host } {""")
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"SharedGuest.lean"],
                                       text=True).splitlines()
        self.assertEqual(len(rows), 128)
        for row in rows:
            ready, attempts, left = map(int, row.split())
            lines.append(f"        assert probe({ready}, 16, false, {attempts}, {left})")
            sent = min(4, attempts)
            lines.append(f"        assert probe({ready}, 4, false, {sent}, {ready-1-sent})")
            lines.append(f"        assert probe({ready}, 4, true, 0, {ready-1})")
        program = "\n".join(lines + ["    }", "}"])
        for refusal in ("", "Full", "Closed"):
            code = program
            if refusal:
                start = f".Err(.{refusal} {{ item }}) => {{\n                "
                call = "restore_guest(mut state, move item)"
                code = change(code, "count: u64) {", "count: u64) needs { std.sys.Net } {")
                code = change(code, start + call, start + "discard_transfer(move item)")
            status, log = test_storage.native(code)
            self.assertEqual(status, int(bool(refusal)), log)
            if refusal:
                self.assertIn("assert failed in wire:shared capacity", log)

    def test_witness(self):
        from . import shared_dispatch
        for suffix, reverse, expected, visits in (
            ("", False, 1, [(24, 1), (4, 1)]),
            ("-reverse", True, 0, [(4, 2), (16, 2)]),
        ):
            path = HERE / f"shared-dispatch{suffix}.jsonl"
            with redirect_stdout(StringIO()) as log:
                self.assertEqual(shared_dispatch.run(path, reverse=reverse), expected)
            lines = [line for line in log.getvalue().splitlines() if line.startswith("complete visits")]
            self.assertEqual(lines, [f"complete visits {n} peak for one publication {p}" for n, p in visits])
