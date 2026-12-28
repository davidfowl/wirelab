"""Exercise the native decisions from check_clock and put_back under one table lock."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import armed_idle, test_occupancy, test_quiet_table as quiet, test_storage, test_turn
from ..switch_build import change

FN = test_turn.boundary.function


def source():
    with patch.object(armed_idle.prefix_mirror, "skip", armed_idle.armed):
        return test_occupancy.source()


def extract(src):
    snapshot = FN(src, "check_clock").split("        let full = ", 1)[1].split("\n    }", 1)[0]
    put = FN(src, "put_back").split("            let before = ", 1)[1].split("\n        }\n    }", 1)[0]
    put = change(put, "if guest.closing { sweep(listener, mut table, move guest) } else {", "{")
    put = change(put, "if more { table.news[place] = true }", "assert !more")
    stub = change(quiet.STUB, "    candidates: u64 = 0,", """    candidates: u64 = 0,
    awaiting_idle: bool = false,
    vacant: Vec<u64> = [],
    group: Option<u64> = .Some(1),
    ending: bool = false,""")
    parts = [FN(src, fn) for fn in ("sit", "stand", "candidate_stamp", "probe_table")]
    extra = """
priv fn snapshot(mut table: Table) -> bool {
    let (_, _, probe) = {
        let full = SNAPSHOT
    }
    !probe
}
priv fn put(mut table: Table, move guest: Guest) -> bool {
    let (again, call) = {
        let before = PUT
    }
    release(move again)
    call
}
""".replace("SNAPSHOT", snapshot).replace("PUT", put)
    return "\n".join([stub, *parts, extra, quiet.WORK]).replace(" needs { std.sys.Net }", "")


CASES = """
test "one request" {
    let seats = Vec.new_linear<Option<Guest>>()
    for _ in 0..2 { seats.push_linear(.None) }
    let table = Table { seats: move seats, next: 100 }
    assert snapshot(mut table)
    let partial = std.bytes.Bytes.new()
    partial.push_bytes(b"G")
    assert !put(mut table, Guest { place: 0, head: move partial })
    assert table.awaiting_idle
    assert put(mut table, Guest { place: 1 })
    assert !table.awaiting_idle
    release(stand(mut table, 0))
    assert !snapshot(mut table)
    for _ in 0..40 {
        release(stand(mut table, 1))
        assert !put(mut table, Guest { place: 1 })
    }
    release(stand(mut table, 1))
    assert snapshot(mut table)
    // A poll ended for another reason. An idle refill bypassed put_back.
    sit(mut table, Guest { place: 0 })
    let prefix = std.bytes.Bytes.new()
    prefix.push_bytes(b"G")
    assert !put(mut table, Guest { place: 1, head: move prefix })
    assert table.awaiting_idle
    assert !snapshot(mut table)
    assert !table.awaiting_idle
    let Table { seats: rest, .. } = move table
    rest.drain_with { move item => release(move item) }
}
"""


class Armed(unittest.TestCase):
    def test_native(self):
        code = extract(source()) + CASES
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for rule in ("table.awaiting_idle && table.candidates != 0",
                     "table.candidates > before", "false"):
            altered = change(code, "table.awaiting_idle && table.candidates > before", rule)
            status, log = test_storage.native(altered)
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:one request", log)

    def test_lean(self):
        src = source()
        clock = FN(src, "check_clock")
        arm = next(s.strip() for s in clock.splitlines() if "table.awaiting_idle =" in s)
        put = FN(src, "put_back")
        decide = put[put.index("let resumed ="):put.index("(Option<Guest>.None, resumed")]
        body = (arm + "\n    let armed = table.awaiting_idle\n    " + decide)
        body = body.replace("table.group is .Some(_)", "grouped").replace("table.awaiting_idle", "pending")
        body = body.replace("table.candidates", "count", 1).replace("table.candidates", "after")
        code = FN(src, "probe_table") + """
priv fn verify(grouped: bool, full: bool, count: u64, before: u64, after: u64, a: bool, b: bool, c: bool) {
    let pending = false
    BODY
    assert a == armed && b == resumed && c == pending
}
test "decisions" {
""".replace("BODY", body)
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("ArmedIdle.lean")], text=True).splitlines()
        self.assertEqual(len(rows), 108)
        status, log = test_storage.native(code + "".join("    verify(" + ", ".join(r.split()) + ")\n"
                                                       for r in rows) + "}\n")
        self.assertEqual(status, 0, log)

    def test_order(self):
        with patch.object(quiet, "source", source):
            quiet.QuietNative("test_ring_guard").test_ring_guard()
        watch = FN(source(), "keep_watch")
        order = ["waiting.store(true", "check_clock(", "if full && probe", "make_room(",
                 "if crowded && probe", "std.sys.Poll.wait("]
        self.assertEqual(sorted(order, key=watch.index), order)
