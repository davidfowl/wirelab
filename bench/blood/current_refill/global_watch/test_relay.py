"""Exercise actual helper pops and nonblocking offers with controlled demand."""
from pathlib import Path
import subprocess
import unittest

from . import floating, relay, test_storage, test_turn

FIXTURE = """
priv linear struct Guest { tag: u64 }
priv linear struct Watch { due: Vec<Guest> }
priv struct Room { aside: std.sync.Mutex<Option<Watch>> }
priv struct Acceptor { room: Room }
priv fn drop_watch(move watch: Watch) {
    let Watch { due } = move watch
    due.drain_with { move guest => let Guest { .. } = move guest }
}
"""

CASES = """
priv fn receive(hints: std.sync.Channel<RelayHint>) -> RelayHint {
    let .Ok(hint) = hints.try_recv() else {
        assert false
        return RelayHint { part: 0, budget: 0 }
    }
    hint
}

test "relay" {
    let pending = Vec.new_linear<Guest>()
    for i in 0..25 { pending.push_linear(Guest { tag: i }) }
    let watch = Watch { due: move pending }
    let listener = Acceptor { room: Room { aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)) } }
    let hints = std.sync.Channel.new<RelayHint>(4)
    let seen: Vec<u64> = []
    // Simulate four occupied entries before the first visit.
    for n in 0..4 { offer_relay(hints, n, 1) }
    help_here(RelayHint { part: 3, budget: 4 }, hints, listener, mut seen)
    assert seen.len() == 8
    for n in 0..4 {
        let got = receive(hints)
        assert got.part == n && got.budget == 1
    }
    assert (hints.try_recv()) is .Err(_)
    help_here(RelayHint { part: 3, budget: 4 }, hints, listener, mut seen)
    assert seen.len() == 16
    let next = receive(hints)
    assert next.part == 3 && next.budget == 2
    assert (hints.try_recv()) is .Err(_)
    help_here(next, hints, listener, mut seen)
    assert seen.len() == 24
    let last = receive(hints)
    assert last.part == 3 && last.budget == 1
    help_here(last, hints, listener, mut seen)
    help_here(last, hints, listener, mut seen)
    assert seen.len() == 25
    for i in 0..25 { assert seen[i] == 24 - i }
    assert (hints.try_recv()) is .Err(_)
    let rest = listener.room.aside.with { slot => std.mem.replace(mut slot, .None) }
    help_here(last, hints, listener, mut seen)
    assert seen.len() == 25
    assert (hints.try_recv()) is .Err(_)
    if move rest is .Some(other) { drop_watch(move other) } else { assert false }
    let Acceptor { room } = move listener
    let Room { aside } = move room
    let old = std.sync.Mutex.into_inner(move aside)
    if move old is .Some(other) { drop_watch(move other) }
    std.sync.Channel.close_drain(move hints) { move _item => () }
}
"""


def source():
    return relay.workers(floating.workers(test_storage.original("shutdown")))


def fixture(src):
    pop = test_turn.boundary.function(test_storage.original("room"), "pop_due")
    take = test_turn.boundary.function(src, "borrow_ready").replace(" needs { std.sys.Net }", "")
    # Substitute the handler and cancellation probe. No network or scheduler.
    body = src.split("priv fn help_here<")[1].split("\n}", 1)[0].split("\n", 1)[1]
    body = relay.change(body, "if std.tasks.scope_cancelled() { return }", "")
    body = relay.change(body, "visit_guest(listener, options, app, control, budget, move guest)",
                        "let Guest { tag } = move guest\n        seen.push(tag)")
    helper = ("priv fn help_here(hint: RelayHint, hints: std.sync.Channel<RelayHint>, "
              "listener: Acceptor, mut seen: Vec<u64>) {\n" + body + "\n}")
    return "\n".join([FIXTURE, relay.RULES, pop, take, helper, CASES])


class Relay(unittest.TestCase):
    def test_delivery(self):
        code = fixture(source())
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (("if attempt == 0", "if attempt <= 1"),
                         ("for attempt in 0..8", "for attempt in 0..9"),
                         ("hints, hint.part,", "hints, 0,"),
                         ("let left = watch.due.len()", "let left = watch.due.len() / 2")):
            with self.subTest(control=new):
                status, log = test_storage.native(relay.change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertIn("assert failed in wire:relay", log)

    def test_budget(self):
        lean = Path(__file__).with_name("Relay.lean")
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", lean], text=True)
        checks = []
        for line in rows.splitlines():
            budget, left, count = map(int, line.split())
            checks.append(f"    assert relay_budget({budget}, {left}) == {count}")
        self.assertEqual(len(checks), 170)
        code = relay.RULES + 'test "successor" {\n' + "\n".join(checks) + "\n}\n"
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (("remaining / 8", "remaining / 7"), ("else { budget - 1 }", "else { budget }")):
            status, log = test_storage.native(relay.change(code, old, new))
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:successor", log)

    def test_wiring(self):
        src = source()
        self.assertEqual(src.count("fork { helper("), 4)
        self.assertEqual(src.count("std.sync.Channel.new<RelayHint>(4)"), 1)
        path = src.split("priv fn with_hints(")[1].split("priv fn offers(")[0]
        self.assertEqual(path.count("offer_relay("), 1)
        steps = ["if quick { state.offers }", "state.offers = 0", "set_aside(",
                 "offer_relay(hints, part, count)", "return .Serve(move guest)"]
        self.assertEqual(steps, sorted(steps, key=path.index))
        helper = src.split("priv fn helper<")[1].split("priv fn section(")[0]
        self.assertIn("let part = hint.part", helper)
        for part, name in enumerate("abcd"):
            prefix = f"if part == {part} " if part < 3 else "else "
            self.assertIn(prefix + "{ help_here(hint, hints, " + name + ", options, app, control, budget)", helper)


class Witness(unittest.TestCase):
    def test_limits(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        from .relay_marks import replay
        row = json.loads(Path(__file__).with_name("relay-marks.json").read_text())
        log = StringIO()
        with redirect_stdout(log):
            self.assertEqual(replay(row), 0)
            self.assertIn("workers [0] visits 81 from successor hints 49 peak 1", log.getvalue())
            roots = [line for line in row["marks"] if line.split()[3] == "0"]
            self.assertEqual(replay(dict(row, marks=roots)), 1)
        child = next(line for line in row["marks"] if line.split()[3] != "0")
        invalid = child.split()
        invalid[4] = invalid[3]
        with self.assertRaisesRegex(ValueError, "budget"):
            replay(dict(row, marks=[" ".join(invalid)]))
        with self.assertRaisesRegex(ValueError, "overlap"):
            replay(dict(row, marks=[child, child]))
