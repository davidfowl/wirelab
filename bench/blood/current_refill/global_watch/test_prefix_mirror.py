"""Compare actual directory values and count writes independently."""
from pathlib import Path
import re
import subprocess
import unittest
from unittest.mock import patch

from . import natural_vacancy as nv, prefix_mirror, test_natural_vacancy as vacancy
from . import test_quiet_table, test_storage, test_turn
from ..switch_build import change

CASES = """
priv fn observe(group: view std.sync.Shared<Directory>, expected: u64, writes: u64, epoch: u64) {
    group.with { dir =>
        assert dir.a.with { slots => slots[0] } == expected
        assert history(dir) == epoch
        assert dir.history.with { h => h.writes } == writes
    }
}

test "directory values" {
    let group = directory(1, 1)
    defer close_directory(move group)
    let seats = Vec.new_linear<Option<Guest>>()
    seats.push_linear(.None)
    let table = Table { group: .Some(group.share()), seats: move seats }
    observe(group, 0, 0, 0)
    filled_slot(table)
    sit(mut table, Guest { place: 0, since: 10 })
    observe(group, 10, 1, 1)
    release(stand(mut table, 0))
    observe(group, NEVER, 2, 1)
    for i in 0..39 {
        let prefix = std.bytes.Bytes.new()
        prefix.push_bytes(b"G")
        sit(mut table, Guest { place: 0, head: move prefix, since: 10 })
        observe(group, NEVER, 2 + COST * (2 * i + 1), 1)
        release(stand(mut table, 0))
        observe(group, NEVER, 2 + COST * (2 * i + 2), 1)
    }
    let base = 2 + COST * 78
    sit(mut table, Guest { place: 0, upload: .Some(1) })
    observe(group, NEVER, base + 1, 1)
    release(stand(mut table, 0))
    sit(mut table, Guest { place: 0, since: 20 })
    observe(group, 20, base + 3, 1)
    release(stand(mut table, 0))
    sit(mut table, Guest { place: 0, closing: true })
    observe(group, NEVER, base + 5, 1)
    release(stand(mut table, 0))
    publish_slot(table, 0, 0)
    observe(group, 0, base + 7, 2)
    filled_slot(table)
    sit(mut table, Guest { place: 0, since: 30 })
    observe(group, 30, base + 8, 3)
    release(stand(mut table, 0))
    let Table { seats: rest, group: link, .. } = move table
    rest.drain_with { move item => release(move item) }
    if move link is .Some(g) { close_directory(move g) }
}
"""


def program(src, cost):
    with patch.object(test_turn, "CASES", ""):
        directory = test_turn.extract(src[src.index("// Slots are 0"):])
    directory = change(directory, "priv struct History {", "priv struct History {\n    writes: u64 = 0,")
    directory = change(directory, "    if stamp == 0 {\n        dir.history.with",
                       "    dir.history.with { h => h.writes += 1 }\n    if stamp == 0 {\n        dir.history.with")
    stub = test_quiet_table.STUB
    stub = stub[stub.index("priv linear struct Guest"):stub.index("priv fn publish_slot")] + stub[stub.index("priv fn drop_guest"):]
    stub = change(stub, "candidates: u64 = 0,", "part: u64 = 0,\n    group: Option<std.sync.Shared<Directory>>,")
    methods = [test_turn.boundary.function(src, name).replace(" needs { std.sys.Net }", "")
               for name in ("sit", "stand", "publish_slot", "bump", "filled_slot")]
    return "\n".join([directory, stub, *methods, CASES.replace("COST", str(cost))])


class PrefixMirror(unittest.TestCase):
    def check_fresh(self, src):
        # Tripwires on the generated room, not a Blood parser. A new
        # constructor or direct seat writer needs a fresh ownership review.
        self.assertEqual(len(re.findall(r"\bGuest\s*\{", src)), 3)  # type, drop, accept
        self.assertEqual(len(re.findall(r"\bmut\s+table\.seats\b", src)), 2)
        self.assertNotRegex(src, r"table\.seats\[[^]]+\]\s*=(?!=)")
        guest = src.split("priv linear struct Guest {", 1)[1].split("\n}", 1)[0]
        self.assertIn("head: std.bytes.Bytes = std.bytes.Bytes.new()", guest)
        accept = test_turn.boundary.function(src, "accept_some")
        fresh = accept.split("let guest = Guest {", 1)[1].split("sit(mut table,", 1)[0]
        self.assertNotIn("head:", fresh)
        self.assertNotIn("guest.head", fresh)
        self.assertIn("filled_slot(table)", fresh)

    def test_fresh(self):
        src = prefix_mirror.skip(nv.recheck(vacancy.source()))
        self.check_fresh(src)
        for extra in ("let another = Guest {}", "table.seats[i] = .None", "take(mut table.seats)"):
            with self.assertRaises(AssertionError):
                self.check_fresh(src + "\n" + extra)
        with self.assertRaises(AssertionError):
            self.check_fresh(change(src, "let guest = Guest {", "let guest = Guest { head: move buffered,"))

    def test_writes(self):
        old = nv.recheck(vacancy.source())
        new = prefix_mirror.skip(old)
        for code, cost in ((old, 1), (new, 0)):
            status, log = test_storage.native(program(code, cost))
            self.assertEqual(status, 0, log)
        for broken in (old, change(new, "if guest.head.len() == 0 {\n        let stamp",
                                   "if guest.head.len() != 0 {\n        let stamp"),
                       change(new, "is .Some(guest) && guest.head.len() == 0 {\n        publish_slot",
                              "is .Some(guest) && guest.head.len() != 0 {\n        publish_slot")):
            status, log = test_storage.native(program(broken, 0))
            self.assertEqual(status, 1, log)
            self.assertIn("wire:observe", log)

    def test_lean(self):
        subprocess.run(["lean", "-DwarningAsError=true", Path(__file__).with_name("PrefixMirror.lean")], check=True)
