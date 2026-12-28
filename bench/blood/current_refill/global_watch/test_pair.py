"""Protect pair order, bounded demand and the actual native take."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import model, pair, pair_marks, pair_trial, test_storage, test_turn

HERE = Path(__file__).parent


class Pair(unittest.TestCase):
    def test_schedule(self):
        model.check("safe", module="Pair")
        model.check("locked", "covered = TRUE", module="Pair")
        model.check("copy", "jobs = <<2, 3>>", module="Pair")
        model.check("swap", "<<2, 1>>", module="Pair")
        model.check("drop", "served = <<1>>", module="Pair")
        model.check("witness", "served = <<3, 1, 2>>", module="Pair")

    def test_limit(self):
        subprocess.run(["lean", "-DwarningAsError=true", HERE / "Pair.lean"], check=True)
        src = pair.workers(pair.floating.workers(test_storage.original("shutdown")))
        here = src.split("priv fn help_here<")[1].split("priv fn helper<")[0]
        self.assertEqual(here.count("for _ in 0..4 {"), 1)
        self.assertEqual(here.count("borrow_ready("), 1)
        self.assertEqual(here.count("visit_guest(listener, options, app, control, budget,"), 2)
        self.assertLess(here.index("move one)"), here.index("move two)"))

    def test_pop(self):
        src = pair.workers((HERE / "floating.blood.in").read_text())
        pop = test_turn.boundary.function(test_storage.original("room"), "pop_due")
        take = test_turn.boundary.function(src, "borrow_ready").replace(" needs { std.sys.Net }", "")
        fixture = """
priv linear struct Guest { tag: u64 }
priv linear struct Watch { due: Vec<Guest> }
priv struct Room { aside: std.sync.Mutex<Option<Watch>> }
priv struct Acceptor { room: Room }
priv fn drop_watch(move watch: Watch) {
    let Watch { due } = move watch
    due.drain_with { move guest => let Guest { .. } = move guest }
}

priv fn tag(move item: Option<Guest>) -> u64 {
    let .Some(guest) = move item else { return 0 }
    let Guest { tag } = move guest
    tag
}

priv fn read_pair(listener: Acceptor) -> u64 {
    let (a, b) = borrow_ready(listener)
    tag(move a) * 10 + tag(move b)
}

test "two pops" {
    let pending = Vec.new_linear<Guest>()
    for i in 1..4 { pending.push_linear(Guest { tag: i }) }
    let watch = Watch { due: move pending }
    let listener = Acceptor { room: Room { aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)) } }
    assert read_pair(listener) == 32
    assert read_pair(listener) == 10
    assert read_pair(listener) == 0
    let rest = listener.room.aside.with { slot => std.mem.replace(mut slot, .None) }
    assert read_pair(listener) == 0
    if move rest is .Some(other) { drop_watch(move other) } else { assert false }
    let Acceptor { room } = move listener
    let Room { aside } = move room
    let old = std.sync.Mutex.into_inner(move aside)
    if move old is .Some(other) { drop_watch(move other) }
}
"""
        code = "\n".join((pop, take, fixture))
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for before, after in (("move job, move extra", "move extra, move job"),
                              ("let second = pop_due(mut watch)", "let second = Option<Guest>.None")):
            status, log = test_storage.native(pair.change(code, before, after))
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:two pops", log)

    def test_identity(self):
        runner = pair_trial.trial
        rows = (HERE / "pair-hot.jsonl").read_text().splitlines()
        with redirect_stdout(StringIO()):
            self.assertFalse(pair_trial.run(HERE / "pair-hot.jsonl"))
        self.assertEqual(len(rows), 25)
        for k, v in (("helpers", 0), ("server", pair_trial.PINS["fixed"]),
                     ("variant", "single"), ("workers", [2]*4), ("slots", [512]*4),
                     ("reused", 999)):
            bad = dict(json.loads(rows[1]), **{k: v})
            with pair_trial.patch.multiple(runner, PINS=pair_trial.PINS, identity=pair_trial.roles):
                with self.assertRaises(ValueError):
                    runner.read([rows[0], json.dumps(bad), *rows[2:]], runner.plan())

    def check_incomplete(self, name):
        output = StringIO()
        with self.assertRaises(SystemExit) as status, redirect_stdout(output):
            pair_trial.run(HERE / name, True)
        self.assertEqual(status.exception.code, 1)
        self.assertIn("established connections", output.getvalue())
        self.assertEqual(output.getvalue().count("failed trial"), 1)

    def test_incomplete(self):
        for name in ("pair-hot-miss.jsonl", "pair-hot-repeat.jsonl"):
            self.check_incomplete(name)

    def test_partners(self):
        rows = (HERE / "pair-marks.jsonl").read_text().splitlines()
        for line, shape in zip(rows, ("single", "spread"), strict=True):
            row = json.loads(line)
            count, normal, high = pair_marks.waits(row, shape)
            self.assertTrue(count > 0 and 0 < normal <= high)
            event = row["marks"][0].split()
            event[3] = event[2]
            with self.assertRaisesRegex(ValueError, "identity"):
                pair_marks.waits(dict(row, marks=[" ".join(event)]), shape)
            with self.assertRaisesRegex(ValueError, "order"):
                pair_marks.waits(dict(row, marks=[row["marks"][0]]*2), shape)
