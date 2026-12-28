"""Exercise the emitted seat transitions and check the watch/waker wiring."""
from pathlib import Path
import subprocess
import unittest

from . import build, quiet_table, test_storage, test_turn

HERE = Path(__file__).parent
STUB = """
priv const NEVER: u64 = 18446744073709551615
priv linear struct Guest {
    place: u64,
    until: u64 = 500,
    since: u64 = 1,
    head: std.bytes.Bytes = std.bytes.Bytes.new(),
    closing: bool = false,
    upload: Option<u64> = .None,
}
priv struct Table {
    candidates: u64 = 0,
    seats: Vec<Option<Guest>>,
    next: u64 = NEVER,
}
priv fn publish_slot(table: view Table, place: u64, stamp: u64) {}
priv fn drop_guest(move guest: Guest) { let Guest { .. } = move guest }
priv fn release(move item: Option<Guest>) {
    if move item is .Some(g) { drop_guest(move g) }
}
"""
WORK = """
test "local candidates" {
    let seats = Vec.new_linear<Option<Guest>>()
    for _ in 0..2 { seats.push_linear(.None) }
    let table = Table { seats: move seats }
    let prefix = std.bytes.Bytes.new()
    prefix.push_bytes(b"G")
    sit(mut table, Guest { place: 0, head: move prefix })
    sit(mut table, Guest { place: 1, upload: .Some(1) })
    assert table.candidates == 0
    release(stand(mut table, 0))
    release(stand(mut table, 1))
    sit(mut table, Guest { place: 0, closing: true })
    sit(mut table, Guest { place: 1, since: NEVER })
    assert table.candidates == 0
    for n in 0..2 {
        release(stand(mut table, n))
        sit(mut table, Guest { place: n })
        assert table.candidates == n + 1
    }
    release(stand(mut table, 1))
    release(stand(mut table, 1))
    assert table.candidates == 1
    release(stand(mut table, 0))
    assert table.candidates == 0
    let Table { seats: rest, .. } = move table
    rest.drain_with { move item => release(move item) }
}
"""


RETURN = """
test "first idle after snapshot" {
    let seats = Vec.new_linear<Option<Guest>>()
    seats.push_linear(.None)
    let table = Table { seats: move seats, next: 100 }
    assert !probe_table(table.group is .Some(_), table.candidates)
    let guest = Guest { place: 0, until: 500 }
    let (again, call) = {
RETURN_PATH
    }
    release(move again)
    assert call
    release(stand(mut table, 0))
    let Table { seats: rest, .. } = move table
    rest.drain_with { move item => release(move item) }
}
"""


def after_snapshot(src):
    # Select put_back's local parking path. No readiness report, shutdown,
    # closing, earlier deadline or vacancy can independently request a wake.
    function = test_turn.boundary.function
    decision = function(src, "put_back").split("            let before = ", 1)[1].split("\n        }\n    }", 1)[0]
    body = "            let before = " + decision
    body = quiet_table.change(body, "if guest.closing { sweep(listener, mut table, move guest) } else {", "{")
    body = quiet_table.change(body, "if more { table.news[place] = true }", "assert !more")
    fixture = STUB.replace("    seats: Vec<Option<Guest>>,", """    seats: Vec<Option<Guest>>,
    vacant: Vec<u64> = [],
    group: Option<u64> = .Some(1),
    ending: bool = false,""")
    parts = [function(src, name) for name in ("candidate_stamp", "sit", "stand", "probe_table", "wake_table")]
    return "\n".join([fixture, *parts, RETURN.replace("RETURN_PATH", body)]).replace(" needs { std.sys.Net }", "")


def source():
    return quiet_table.quiet(build.candidate(test_storage.original("room")))


class QuietNative(unittest.TestCase):
    def test_after_snapshot(self):
        original = build.candidate(test_storage.original("room"))
        result, log = test_storage.native(after_snapshot(quiet_table.quiet(original)))
        self.assertEqual(result, 0, log)
        result, log = test_storage.native(after_snapshot(quiet_table.omit_ring(original)))
        self.assertEqual(result, 1, log)
        self.assertIn("assert failed in wire:first idle after snapshot", log)

    def test_watch(self):
        src = source()
        watch = test_turn.boundary.function(src, "keep_watch")
        steps = ["waiting.store(true", "check_clock(", "if full && probe", "make_room(",
                 "if crowded && probe", "std.sys.Poll.wait("]
        self.assertEqual(sorted(steps, key=watch.index), steps)
        put = test_turn.boundary.function(src, "put_back")
        steps = ["let before = table.candidates", "sit(mut table", "wake_table(", "resumed || early",
                 "if call && listener.room.waiting.load", "ring(listener.room)"]
        self.assertEqual(sorted(steps, key=put.index), steps)
        self.assertIn("probe_table(table.group is .Some(_), table.candidates)", src)

    def test_native(self):
        src = source()
        parts = [test_turn.boundary.function(src, name) for name in
                 ("candidate_stamp", "sit", "stand", "probe_table", "wake_table")]
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        HERE / "QuietTable.lean"], text=True).splitlines()
        self.assertEqual(len(rows), 36)
        checks = ['test "decision" {']
        for row in rows:
            group, full, old, new, scan, wake = row.split()
            checks += [f"    assert probe_table({group}, {old}) == {scan}",
                       f"    assert wake_table({group}, {full}, {old}, {new}) == {wake}"]
        code = "\n".join([STUB, *parts, WORK, *checks, "}"]).replace(" needs { std.sys.Net }", "")
        result, log = test_storage.native(code)
        self.assertEqual(result, 0, log)
        for old, new, where in (("guest.head.len() != 0", "false", "local candidates"),
                                ("table.candidates -= 1", "table.candidates -= 0", "local candidates"),
                                ("after != 0", "after > 1", "decision"),
                                ("!grouped || before != 0", "true", "decision")):
            result, log = test_storage.native(code.replace(old, new))
            self.assertEqual(result, 1, log)
            self.assertIn(f"assert failed in wire:{where}", log)

    def test_ring_guard(self):
        # The worker can decide to notify and still suppress the actual
        # call. Extract the whole post-lock guard including the call site.
        def compile_guard(src):
            put = test_turn.boundary.function(src, "put_back")
            guard = put.split("\n    }\n    if call", 1)[1].split("\n    if move again", 1)[0]
            guard = quiet_table.change("if call" + guard, "listener.room.waiting.load(.SeqCst)", "waiting")
            guard = quiet_table.change(guard, "ring(listener.room)", "rings += 1")
            return test_storage.native("""
test "delivery guard" {
    for i in 0..4 {
        let call = i >= 2
        let waiting = i % 2 == 1
        let rings: u64 = 0
        GUARD
        assert rings == (if i == 3 { 1 } else { 0 })
    }
}
""".replace("GUARD", guard))

        src = source()
        status, log = compile_guard(src)
        self.assertEqual(status, 0, log)
        for extra in (" && false", " || call"):
            broken = quiet_table.change(src, "if call && listener.room.waiting.load(.SeqCst) {",
                                        "if call && listener.room.waiting.load(.SeqCst)" + extra + " {")
            status, log = compile_guard(broken)
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:delivery guard", log)
