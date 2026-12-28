"""Exercise ownership, accounting, capture identity and the missing snapshot."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import floating, floating_trial as trial, model, test_storage, test_turn, visits

HERE = Path(__file__).parent


class Floating(unittest.TestCase):
    def test_schedules(self):
        model.check("safe", module="Floating")
        model.check("copy", "job = 1", "aside = TRUE", module="Floating")
        model.check("stale", "fresh = TRUE", "job = 0", module="Floating")
        model.check("locked", "inside = TRUE", module="Floating")
        model.check("wrong", "room = 2", module="Floating")
        model.check("witness", "fresh = TRUE", "done = {2}", module="Floating")

    def test_positions(self):
        for reverse in (False, True):
            plan = trial.plan(reverse)
            for position in range(5):
                self.assertCountEqual([step[1:] for step in plan[position::5]], trial.ORDER)
        self.assertEqual(trial.plan()[::-1], trial.plan(True))

    def test_arm(self):
        lines = (HERE / "floating-hot.jsonl").read_text().splitlines()
        trial.read(lines, trial.plan())
        for key, value in (("helpers", 0), ("workers", [2]*4), ("reused", 999),
                           ("slots", [512]*4), ("server", trial.PINS["fixed"])):
            bad = json.loads(lines[1])
            bad[key] = value
            with self.assertRaises(ValueError):
                trial.read([lines[0], json.dumps(bad), *lines[2:]], trial.plan())
        with self.assertRaises(ValueError):
            trial.read(lines[:-1], trial.plan())

    def test_snapshot_miss(self):
        lines = (HERE / "floating-hot-miss.jsonl").read_text().splitlines()
        log = StringIO()
        with self.assertRaises(SystemExit) as result, redirect_stdout(log):
            trial.read(lines, trial.plan(True))
        self.assertEqual(result.exception.code, 1)
        self.assertIn("established connections", log.getvalue())
        self.assertEqual(log.getvalue().count("failed trial"), 1)

    def test_trace(self):
        rows = (HERE / "visits.jsonl").read_text().splitlines()
        for line, shape in zip(rows, ("single", "spread"), strict=True):
            row = json.loads(line)
            workers, parts, peak = visits.helpers(row, shape)
            self.assertEqual(sum(parts), sum(workers))
            self.assertGreaterEqual(peak, 2)
            left, right = row["window"]
            active = next(mark for mark in row["marks"] if left <= int(mark.split()[-2])
                          and int(mark.split()[-1]) <= right)
            with self.assertRaisesRegex(ValueError, "overlap"):
                visits.helpers(dict(row, marks=[active, active]), shape)
            with self.assertRaisesRegex(ValueError, "missing work"):
                visits.helpers(dict(row, marks=[]), shape)

    def test_channel_and_owner(self):
        src = floating.workers(test_storage.original("shutdown"))
        self.assertIn("std.sync.Channel.new<u64>(4)", src)
        self.assertEqual(src.count("fork { helper("), 4)
        self.assertEqual(src.count("if (hints.try_send(part))"), 1)
        self.assertEqual(src.count("for _ in 0..8 {"), 1)
        path = src.split("priv fn with_hints(")[1]
        self.assertLess(path.index("set_aside("), path.index("hints.try_send(part)"))
        decision = path.split("priv fn helper<")[1].split("priv fn section(")[0]
        for part, name in enumerate("abcd"):
            prefix = f"if part == {part} " if part < 3 else "else "
            self.assertIn(prefix + "{ help_here(" + name + ", options, app, control, budget)", decision)

    def test_pop(self):
        src = (HERE / "floating.blood.in").read_text()
        pop = test_turn.boundary.function(test_storage.original("room"), "pop_due")
        rules = src[:src.index("priv fn help_here")].replace(" needs { std.sys.Net }", "")
        fixture = """
priv linear struct Guest { tag: u64 }
priv linear struct Watch { due: Vec<Guest> }
priv struct Room { aside: std.sync.Mutex<Option<Watch>> }
priv struct Acceptor { room: Room }
priv fn drop_watch(move watch: Watch) {
    let Watch { due } = move watch
    due.drain_with { move guest => let Guest { .. } = move guest }
}

priv fn take(listener: Acceptor) -> u64 {
    let found = borrow_ready(listener)
    let .Some(guest) = move found else { return 0 }
    let Guest { tag } = move guest
    tag
}

test "visit" {
    let pending = Vec.new_linear<Guest>()
    pending.push_linear(Guest { tag: 1 })
    pending.push_linear(Guest { tag: 2 })
    let watch = Watch { due: move pending }
    let listener = Acceptor { room: Room { aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)) } }
    assert take(listener) == 2
    assert take(listener) == 1
    assert take(listener) == 0
    let rest = listener.room.aside.with { slot => std.mem.replace(mut slot, .None) }
    assert take(listener) == 0
    if move rest is .Some(other) { drop_watch(move other) } else { assert false }
    let Acceptor { room } = move listener
    let Room { aside } = move room
    let old = std.sync.Mutex.into_inner(move aside)
    if move old is .Some(other) { drop_watch(move other) }
}

test "offer limit" {
""" + "".join(f"    assert offers({n}) == {min(4, n // 8)}\n" for n in range(42)) + "}\n"
        code = pop + "\n" + rules + fixture
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for before, after, test in (("ready < 8", "ready <= 8", "offer limit"),
                                    ("let found = pop_due(mut watch)", "let found = Option<Guest>.None", "visit")):
            status, log = test_storage.native(floating.change(code, before, after))
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:" + test, log)
