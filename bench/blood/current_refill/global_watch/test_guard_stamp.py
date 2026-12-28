"""Check watchdog eligibility and the actual watch transfer in native Blood."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import guard_marks, guard_stamp, test_local_pop, test_storage, test_turn
from ..switch_build import change

HERE = Path(__file__).parent

CASES = """
priv fn due(since: u64, now: u64) -> bool {
    CONDITION
}

priv fn check_stamp(observed: u64, stamp: u64, now: u64, expired: bool, expected: bool) {
    assert due(observed, now) == expired
    let listener = make_case(50000, 0)
    listener.room.since.store(stamp, .SeqCst)
    let claimed = guard_take(listener, observed)
    let actual = listener.room.since.load(.SeqCst)
    let took = false
    if move claimed is .Some(watch) {
        drop_watch(move watch)
        took = true
    }
    let intact = false
    if take_up(listener) is .Some(watch) {
        drop_watch(move watch)
        intact = true
    }
    finish(move listener)
    assert took == expected
    assert intact != expected
    assert actual == if expected { 0 } else { stamp }
}

test "refresh" {
    provide { std.sys.Host } {
        let listener = make_case(50000, 0)
        defer finish(move listener)
        listener.room.since.store(1, .SeqCst)
        let observed = listener.room.since.load(.SeqCst)
        match (local_work(listener)) {
            .GuestReady(guest) => { let Guest { tag } = move guest
                                    assert tag == 1 },
            item => { whole(move item)
                      assert false },
        }
        let current = listener.room.since.load(.SeqCst)
        assert current > observed
        if guard_take(listener, observed) is .Some(watch) {
            drop_watch(move watch)
            assert false
        }
        assert listener.room.since.load(.SeqCst) == current
        check_next(listener, true)
        assert due(current, current + WATCH_NS)
        if guard_take(listener, current) is .Some(watch) { drop_watch(move watch) } else { assert false }
        assert listener.room.since.load(.SeqCst) == 0
    }
}
"""


def program():
    room = guard_stamp.room(test_storage.original("room"), False, False)
    guard = test_turn.boundary.function(room, "guard_open")
    gate, = [line.strip() for line in guard.splitlines() if "now >= since +" in line]
    interval, = [line for line in room.splitlines() if line.startswith("priv const WATCH_NS:")]
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"GuardStamp.lean"],
                                   text=True).splitlines()
    if len(rows) != 36:
        raise ValueError("Lean vectors")
    checks = ["    check_stamp(" + ", ".join(row.split()) + ")" for row in rows]
    return "\n".join([test_local_pop.fixture(), interval,
                      test_turn.boundary.function(room, "guard_take"),
                      test_local_pop.CASES.split('test "local"')[0],
                      change(CASES, "CONDITION", gate.removeprefix("if ").removesuffix(" {")),
                      'test "stamp" {', *checks, "}"])


class Stamp(unittest.TestCase):
    def test_policy(self):
        src = program()
        status, log = test_storage.native(src)
        self.assertEqual(status, 0, log)
        for old, new, name in (
            ("now >= since +", "now > since +", "check_stamp"),
            (guard_stamp.CHECK, "        listener.room.since.store(0, .SeqCst)", "refresh"),
            ("if !current { return", "if !current { listener.room.since.store(0, .SeqCst)\n            return",
             "check_stamp"),
        ):
            status, log = test_storage.native(change(src, old, new))
            self.assertEqual(status, 1, log)
            self.assertIn("wire:" + name, log)

    def test_wiring(self):
        for prior, marked in ((True, True), (False, False), (False, True)):
            src = guard_stamp.room(test_storage.original("room"), prior, marked)
            guard = test_turn.boundary.function(src, "guard_open")
            self.assertIn("else if guard_take(listener, since) is .Some(watch)", guard)
            self.assertNotIn("take_up(listener)", guard)
            take = test_turn.boundary.function(src, "guard_take")
            if not prior:
                self.assertLess(take.index("aside.with"), take.index("compare_exchange"))
                self.assertLess(take.index("compare_exchange"), take.index("std.mem.replace"))
            self.assertEqual("transfer.store" in take, marked)

    def test_trace(self):
        for prior, path, misses in ((True, "prior-stamp.json", 3), (False, "stamp-marks.json", 4)):
            row = json.loads((HERE/path).read_text())
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(guard_marks.replay(row, prior), int(not prior))
                self.assertIn(f"('donor with 0 ready', {misses})", output.getvalue())
                marks = [line.removesuffix("133") + "132" if line.endswith(" 0 133") else line
                         for line in row["marks"]]
                stale = dict(row, marks=marks)
                if prior:
                    self.assertEqual(guard_marks.replay(stale, prior), 0)
                    self.assertIn("guard-stale", output.getvalue())
                else:
                    with self.assertRaisesRegex(ValueError, "stale take"):
                        guard_marks.replay(stale, prior)
                with self.assertRaisesRegex(ValueError, "transfer"):
                    guard_marks.replay(dict(row, marks=["pop 1 2 4 1 0 262"]), prior)
