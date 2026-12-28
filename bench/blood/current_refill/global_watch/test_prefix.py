"""Compare parked bytes, allocation transfer and boundaries with native Blood."""
from pathlib import Path
import subprocess
import unittest

from . import prefix_buffer as prefix, test_storage, test_turn

HERE = Path(__file__).parent
TRANSFER = """
test "separate peers" {
    let first = std.bytes.Bytes.new()
    first.push_bytes(b"GET")
    first.reserve(IO_BLOCK_BYTES)
    let cap = first.cap()
    assert cap >= IO_BLOCK_BYTES + 3
    assert cap <= 2 * IO_BLOCK_BYTES
    let parked = std.bytes.Bytes.new()
    let spare = std.bytes.Bytes.new()
    park_prefix(mut parked, mut first, mut spare)
    assert std.bytes.eq(parked.view_of(), b"GET")
    assert spare.cap() == cap
    let second = std.bytes.Bytes.new()
    second.push_bytes(b"P")
    resume_prefix(mut second, mut spare)
    assert std.bytes.eq(second.view_of(), b"P")
    assert second.cap() == cap
    assert spare.cap() == 0
    assert std.bytes.eq(parked.view_of(), b"GET")
    second.reserve(IO_BLOCK_BYTES * 2)
    let next = std.bytes.Bytes.new()
    park_prefix(mut next, mut second, mut spare)
    assert std.bytes.eq(next.view_of(), b"P")
    assert spare.cap() == 0
}
"""


class Prefix(unittest.TestCase):
    def test_placement(self):
        idle = prefix.idle(test_storage.original("idle"))
        parked = test_turn.boundary.function(idle, "await_head")
        start = parked.index("park_prefix(")
        self.assertIn("if rx.len() != 0 {", parked[:start])
        self.assertLess(parked.index("visit.since = NEVER", start),
                        parked.index("visit.until = until", start))
        src = prefix.workers(test_storage.original("shutdown"))
        self.assertEqual(src.count("budget, move guest, mut spare)"), 2)
        self.assertIn("if guest.upload is .None { resume_prefix(mut guest.head, mut spare)", src)
        self.assertIn("if visit.parked && visit.upload is .None && visit.cleared.cap() > 0", src)
        self.assertLess(src.index("mut visit.cleared, mut spare"), src.index("guest.large = visit.large"))

    def test_transfer(self):
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        HERE / "Prefix.lean"], text=True).splitlines()
        self.assertEqual(len(rows), 36)
        checks = ['test "capacity" {']
        for row in rows:
            length, cap, expected = row.split()
            checks.append(f"    assert fits_prefix({length}, {cap}) == {expected}")
        limit, = [line for line in test_storage.original("limits").splitlines()
                  if line.startswith("priv const IO_BLOCK_BYTES:")]
        src = prefix.workers(test_storage.original("shutdown"))
        extract = test_turn.boundary.function
        code = "\n".join([limit, extract(src, "fits_prefix"), extract(src, "resume_prefix"),
                          extract(prefix.idle(test_storage.original("idle")), "park_prefix"),
                          TRANSFER, *checks, "}"])
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new, name in (("rx.clear()", "", "separate peers"),
                               ("capacity - IO_BLOCK_BYTES", "capacity", "capacity"),
                               ("rx.cap() <= IO_BLOCK_BYTES * 2", "true", "separate peers")):
            status, log = test_storage.native(code.replace(old, new))
            self.assertEqual(status, 1, log)
            self.assertIn(f"assert failed in wire:{name}", log)

    def test_read_capacity(self):
        idle = prefix.idle(test_storage.original("idle"))
        src = prefix.workers(test_storage.original("shutdown"))
        extract = test_turn.boundary.function
        limit, = [line for line in test_storage.original("limits").splitlines()
                  if line.startswith("priv const IO_BLOCK_BYTES:")]
        fixture = """
test "read before park" {
    provide { std.sys.Host } {
        let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
        defer { std.sys.Net.close(move fd) ?? () }
        let port = std.sys.Net.local_port(fd) ?? 0
        let client = std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None)?
        defer { std.sys.Net.close(move client) ?? () }
        assert (std.sys.Net.send_vectored2(client, b"G", b"") ?? 0) == 1
        let peer = std.sys.Net.accept_nonblocking(fd)?
        defer { std.sys.Net.close(move peer) ?? () }
        let rx = std.bytes.Bytes.new()
        assert (arrived(peer, mut rx)?) is .Some(.Request)
        assert (arrived(peer, mut rx)?) is .None
        let saved = std.bytes.Bytes.new()
        let spare = std.bytes.Bytes.new()
        park_prefix(mut saved, mut rx, mut spare)
        assert std.bytes.eq(saved.view_of(), b"G")
        assert fits_prefix(saved.len(), spare.cap())
        let cap = spare.cap()
        resume_prefix(mut saved, mut spare)
        assert saved.cap() == cap
        assert std.bytes.eq(saved.view_of(), b"G")
    }
}
"""
        status, log = test_storage.native("\n".join([
            limit, "priv enum Next { Request, End, Parked }", extract(idle, "arrived"),
            extract(idle, "park_prefix"), extract(src, "fits_prefix"),
            extract(src, "resume_prefix"), fixture]))
        self.assertEqual(status, 0, log)

    def test_migration(self):
        from . import model
        model.check("safe", module="Prefix")
        model.check("early", "saved =", module="Prefix")
        model.check("dirty", "contents =", module="Prefix")
        model.check("witness", "remaining = <<0, 0>>", module="Prefix")
