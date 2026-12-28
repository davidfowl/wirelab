"""Exercise the generated fan with real permit counters, queue and linear guests."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import credit_marks, room_credit, test_shared_guest as previous
from ..switch_build import change

HERE = Path(__file__).parent


def source():
    return room_credit.reserve(previous.source(True))


def declarations(src):
    return src[src.index("priv struct Credits"):src.index("priv linear struct Transfer")]


def stalled():
    # Only replace the shared adapter, adding its credit argument to the
    # previous fixture. Reuse both the schedule and the assertion.
    src = source()
    with patch.object(previous, "source", return_value=src):
        text = previous.stalled(True)
    text = declarations(src) + text
    text = change(text, "let box0 = std.sync.Channel.new<Transfer>(4)",
                  "let credit = Credits {}\n        let box0 = std.sync.Channel.new<Transfer>(16)")
    text = change(text, "fan(mut state, box0,", "fan(mut state, credit, box0,")
    text = text.replace("budget, box0)", "budget, credit, box0)")
    text = change(text, "discard_transfer(move item)", "discard_transfer(credit, move item)")
    # All other three are served. While the first is still held, a new
    # publication must be able to use all four places in the same room.
    return change(text, "            let before = app.seen", """            let available = credit.a.try_acquire(4)
            if available { credit.a.release(4) }
            let before = app.seen""").replace("assert before == 7", "assert before == 7 && available")


PROBE = """
priv fn fill(credit: Credits, hints: std.sync.Channel<Transfer>, part: u64, depth: u64, expected: u64) -> bool {
    let state = Watch { due: Vec.new_linear<Guest>() }
    for n in 0..depth { state.due.push_linear(Guest { place: n }) }
    fan(mut state, credit, hints, part, 1)
    let good = state.due.len() == depth - expected
    for i in 0..state.due.len() { if state.due[i].place != i { good = false } }
    let Watch { due } = move state
    due.drain_with { move guest => drop_guest(move guest) }
    good
}

priv fn restored(credit: Credits) -> bool {
    let good = true
    for part in 0..4 {
        for i in 0..4 {
            if !reserve_entry(credit, part) { good = false }
        }
        if reserve_entry(credit, part) { good = false }
    }
    good
}

priv fn probe(a: u64, b: u64, c: u64, d: u64, left: u64) -> bool needs { std.sys.Net } {
    let credit = Credits {}
    let hints = std.sync.Channel.new<Transfer>(16)
    let good = true
    if !fill(credit, hints, 0, a, a) { good = false }
    if !fill(credit, hints, 1, b, b) { good = false }
    if !fill(credit, hints, 2, c, c) { good = false }
    if !fill(credit, hints, 3, d, d) { good = false }
    if !fill(credit, hints, 0, 7, 4 - a) { good = false }
    if !fill(credit, hints, 1, 7, 4 - b) { good = false }
    if !fill(credit, hints, 2, 7, 4 - c) { good = false }
    if !fill(credit, hints, 3, 7, 4 - d) { good = false }
    for part in 0..4 {
        if !fill(credit, hints, part, 7, 0) { good = false }
    }
    let got: u64 = 0
    while true {
        let .Ok(item) = hints.try_recv() else { break }
        got += 1
        discard_transfer(credit, move item)
    }
    std.sync.Channel.close_drain(move hints) { move item => discard_transfer(credit, move item) }
    good && got == 16 && got - a - b - c - d == left && restored(credit)
}

priv fn fail_send(closed: bool) -> bool needs { std.sys.Net } {
    let credit = Credits {}
    let hints = std.sync.Channel.new<Transfer>(1)
    if closed { std.sync.Channel.close(hints) }
    let first: u64 = if closed { 0 } else { 1 }
    let good = fill(credit, hints, 0, 7, first)
    if !fill(credit, hints, 1, 7, 0) { good = false }
    std.sync.Channel.close_drain(move hints) { move item => discard_transfer(credit, move item) }
    good && restored(credit)
}

test "reserved capacity" {
    provide { std.sys.Host } {
        assert fail_send(false)
        assert fail_send(true)
"""


def program():
    src = source()
    lines = [declarations(src), *previous.common(src, True), PROBE]
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"RoomCredit.lean"],
                                   text=True).splitlines()
    if len(rows) != 625:
        raise ValueError("vectors")
    for row in rows:
        lines.append("        assert probe(" + ", ".join(row.split()) + ")")
    return "\n".join(lines + ["    }", "}"])


class Reservation(unittest.TestCase):
    def test_stall(self):
        code = stalled()
        status, log = previous.test_storage.native(code)
        self.assertEqual(status, 0, log)
        bad = change(code, "        release_entry(credit, part)\n        if part == 0", "        if part == 0")
        status, log = previous.test_storage.native(bad)
        self.assertEqual(status, 1, log)
        self.assertIn("assert failed in wire:available tail", log)

    def test_all(self):
        code = program()
        status, log = previous.test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (
            ("new<Transfer>(16)", "new<Transfer>(15)"),
            ("    release_entry(credit, part)\n    state.due", "    state.due"),
            ("    release_entry(credit, part)\n    drop_guest", "    drop_guest"),
        ):
            with self.subTest(old=old):
                status, log = previous.test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertIn("assert failed in wire:reserved capacity", log)

    def test_same_capacity(self):
        src = source()
        lines = [declarations(src), *previous.common(src, True)]
        lines.append(PROBE.split("priv fn restored(")[0].replace("part, 1)", "part, offers(depth + 1))"))
        lines.append("""test "same channel" {
    provide { std.sys.Host } {
        let hints = std.sync.Channel.new<Transfer>(16)
        let credit = Credits {}
        let a = fill(credit, hints, 0, 31, 4)
        let b = fill(credit, hints, 1, 7, 4)
        let c = fill(credit, hints, 2, 7, 4)
        let d = fill(credit, hints, 3, 7, 4)
        std.sync.Channel.close_drain(move hints) { move item => discard_transfer(credit, move item) }
        assert a && b && c && d
    }
}""")
        code = "\n".join(lines)
        wide = code.replace("Semaphore.new(4)", "Semaphore.new(16)")
        expected = change(wide, "0, 31, 4)", "0, 31, 16)").replace(", 7, 4)", ", 7, 0)")
        for program, result in ((code, 0), (wide, 1), (expected, 0)):
            status, log = previous.test_storage.native(program)
            self.assertEqual(status, result, log)
            if result:
                self.assertIn("assert failed in wire:same channel", log)

    def test_recorded(self):
        import json
        for suffix, reverse, counts in (("", False, [5, 5, 4, 5]), ("-reverse", True, [4, 5, 5, 4])):
            path = HERE / f"credit-dispatch{suffix}.jsonl"
            with redirect_stdout(StringIO()) as log:
                self.assertEqual(credit_marks.run(path, reverse=reverse), 0)
            self.assertIn(f"accepted by room {counts} at limit [1, 1, 1, 1]", log.getvalue())
            row, = (r for r in map(json.loads, path.read_text().splitlines()) if r["arm"] == "credit")
            i = next(i for i, m in enumerate(row["marks"]) if m.startswith("quota "))
            quota = row["marks"][i]
            row["marks"][i] = quota.replace("quota ", "send ")
            with self.assertRaisesRegex(ValueError, "channel refused"):
                credit_marks.replay(row)
            fields = quota.split()
            fields[-2] = "1"
            row["marks"][i] = " ".join(fields)
            with self.assertRaisesRegex(ValueError, "credit exhaustion"):
                credit_marks.replay(row)
