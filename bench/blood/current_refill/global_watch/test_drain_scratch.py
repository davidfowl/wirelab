"""Measure capacity growth inside the emitted nonblocking sweep."""
from pathlib import Path
import subprocess
import unittest

from . import drain_scratch as drain, test_natural_vacancy as fixture, test_storage, test_turn
from ..switch_build import change


PROBE = """
priv fn publish_slot(table: view Table, place: u64, stamp: u64) {}

priv fn checked(parked: bool, freed: bool, received: u64, grows: u64, retained: u64, empty: bool) {
    assert parked && freed
    assert received == 8
    assert grows == EXPECTED
    assert retained == RETAINED
    assert empty
}

priv fn exercise() needs { std.sys.Net, std.sys.Poll, std.sys.Clock } fails { std.sys.IoError } {
    let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
    defer { std.sys.Net.close(move fd) ?? () }
    let port = std.sys.Net.local_port(fd) ?? 0
    let seats = Vec.new_linear<Option<Guest>>()
    seats.push_linear(.None)
    let table = Table { group: .None, seats: move seats, mode: 0 }
    defer {
        let Table { seats: rest, group, .. } = move table
        rest.drain_with { move item =>
            if move item is .Some(guest) { drop_guest(move guest) }
        }
    }
    let parked = true
    let freed = true
    let empty = true
    for i in 0..8 {
        let client = std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None)?
        defer { std.sys.Net.close(move client) ?? () }
        let peer = std.sys.Net.accept_nonblocking(fd)?
        let sent = std.sys.Net.send_vectored2(client, b"G", b"") ?? 0
        if sent != 1 || !(sample(peer) ?? false) { parked = false }
        let more = sweep(Acceptor {}, mut table, Guest { place: 0, peer: move peer, closing: true })
        if more || table.departures != i || table.total != i + 1 { parked = false }
        if table.discard.len() != 0 { empty = false }
        std.sys.Net.shutdown_write(client) ?? ()
        if stand(mut table, 0) is .Some(guest) {
            if !(sample(guest.peer) ?? false) { freed = false }
            if sweep(Acceptor {}, mut table, move guest) { freed = false }
        } else { parked = false }
        if table.discard.len() != 0 { empty = false }
        if table.departures != i + 1 || table.vacant.len() != 1 { freed = false }
        table.vacant.clear()
    }
    checked(parked, freed, table.total, table.grows, table.discard.cap(), empty)
}

test "drain" {
    provide { std.sys.Host } { exercise()? }
}
"""


def source():
    return drain.prefix_mirror.skip(fixture.nv.recheck(fixture.source()))


def program(src, expected, retained):
    fn = test_turn.boundary.function
    stub = fixture.TYPES.replace("Option<std.sync.Shared<Directory>>", "Option<u64>")
    types = stub.replace("priv struct Table {", """
priv struct Table {
    grows: u64 = 0,
    total: u64 = 0,
""" + drain.FIELD)
    bound, = [line for line in src.splitlines() if line.startswith("priv const SWEEP_READS:")]
    block, = [line for line in test_storage.original("limits").splitlines()
              if line.startswith("priv const IO_BLOCK_BYTES:")]
    wait = change(fn(src, "sample"), ".Some(0)", ".Some(1000000000)")
    sweep = fn(src, "sweep")
    name = "table.discard"
    if drain.READ in sweep:
        name = "discard"
        sweep = change(sweep, drain.READ, """let received = try std.sys.Net.recv_upto(guest.peer, mut discard, IO_BLOCK_BYTES)
        let more = match move received {""")
    read, = [line for line in sweep.splitlines() if "let received =" in line]
    sweep = change(sweep, read, f"""        let capacity = {name}.cap()
{read}
        table.total += {name}.len()
        if {name}.cap() > capacity {{ table.grows += 1 }}""")
    probe = PROBE.replace("EXPECTED", str(expected)).replace("RETAINED", str(retained))
    return "\n".join(["priv const NEVER: u64 = 18446744073709551615", bound, block, types, wait,
                      *(fn(src, n) for n in ("sit", "stand", "vacate")), sweep, probe])


class Drain(unittest.TestCase):
    def test_reuse(self):
        old = source()
        new = drain.reuse(old)
        for src, grows, retained in ((old, 16, 0), (new, 1, 8192)):
            status, log = test_storage.native(program(src, grows, retained))
            self.assertEqual(status, 0, log)

    def test_blocks(self):
        src = drain.reuse(source())
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("DrainScratch.lean")], text=True).splitlines()
        self.assertEqual(len(rows), 6)
        line, = [line for line in src.splitlines() if "if table.discard.cap()" in line]
        check = line.split("if ")[1].split(" {")[0].replace("table.discard.cap()", "capacity")
        block, = [line for line in test_storage.original("limits").splitlines()
                  if line.startswith("priv const IO_BLOCK_BYTES:")]
        lines = [block, f"priv fn kept(capacity: u64) -> u64 {{ if {check} {{ 0 }} else {{ capacity }} }}",
                 'test "block" {']
        for row in rows:
            cap, expected = row.split()
            lines.append(f"    assert kept({cap}) == {expected}")
        code = "\n".join(lines + ["}"])
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for comparison in ("capacity >= IO_BLOCK_BYTES", "false"):
            status, log = test_storage.native(change(code, check, comparison))
            self.assertEqual(status, 1, log)
            self.assertIn("wire:block", log)

    def test_quota(self):
        # Make 16 successive positive reads deterministic by limiting the
        # fixture receive to one byte. Keep the production loop and limit.
        src = drain.reuse(source())
        code = change(program(src, 1, 8192), "mut table.discard, IO_BLOCK_BYTES)", "mut table.discard, 1)")
        code = change(code, 'b"G"', 'b"0123456789abcdef"')
        code = change(code, "sent != 1", "sent != 16")
        code = change(code, "if more ||", "if !more ||")
        code = change(code, "table.total != i + 1", "table.total != (i + 1) * 16")
        code = change(code, "assert received == 8", "assert received == 128")
        code = change(code, "assert retained == 8192", "assert retained > 0 && retained <= 8192")
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for wrong in (change(code, "table.discard.clear()", "()"),
                      change(code, "0..SWEEP_READS", "0..17"),
                      change(code, "    true\n}", "    false\n}")):
            status, log = test_storage.native(wrong)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:checked", log)

    def test_growth_controls(self):
        old = source()
        new = drain.reuse(old)
        for wrong in (program(old, 1, 0),
                      program(change(new, "table.discard.clear()", "table.discard = std.bytes.Bytes.new()"), 1, 0)):
            status, log = test_storage.native(wrong)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:checked", log)
            line, = [n for n, text in enumerate(wrong.splitlines(), 1) if "assert grows" in text]
            self.assertIn(f"scratch.blood:{line}", log)

    def test_oversized(self):
        # Force spare capacity above the cap after every real receive,
        # even at WouldBlock and EOF. Both park and vacancy must drop it.
        code = program(drain.reuse(source()), 24, 0)
        code = change(code, "        table.discard.clear()", """        table.discard.reserve(IO_BLOCK_BYTES + 1)
        table.discard.clear()""")
        code = code.replace("if table.discard.len() != 0", "if table.discard.cap() != 0")
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        status, log = test_storage.native(change(code, "table.discard.cap() > IO_BLOCK_BYTES", "false"))
        self.assertEqual(status, 1, log)
        self.assertIn("wire:checked", log)
