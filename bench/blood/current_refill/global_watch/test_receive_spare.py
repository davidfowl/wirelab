"""Check ownership between visits and count actual receive-buffer growth."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import cutoff, receive_spare as spare, reply_spare, test_storage, test_turn, vacancy_gate
from ..switch_build import change

HERE = Path(__file__).parent
CASES = """
priv struct Visit { head: std.bytes.Bytes = std.bytes.Bytes.new() }

priv fn edge(cap: u64, pending: bool, copy: bool, remaining: u64) {
    let saved = std.bytes.Bytes.with_capacity(cap)
    if cap > 0 { saved.push_byte(71) }
    let worker = std.bytes.Bytes.with_capacity(64)
    start_receive(mut worker, mut saved, pending)
    assert saved.len() == 0
    assert saved.cap() == (if copy { cap } else { 0 })
    assert worker.cap() == (if copy { 64 } else { cap })
    if cap > 0 { assert std.bytes.eq(worker.view_of(), b"G") }
    finish_receive(mut worker, mut saved)
    assert saved.cap() == 0 && worker.len() == 0
    let rx = std.bytes.Bytes.with_capacity(cap)
    if cap > 0 { rx.push_byte(66) }
    finish_receive(mut rx, mut saved)
    assert rx.len() == 0 && rx.cap() == remaining
}

test "switch guests" {
    let a = std.bytes.Bytes.new()
    let b = std.bytes.Bytes.new()
    let worker = std.bytes.Bytes.new()
    let other = std.bytes.Bytes.new()
    a.push_str("GE")
    b.push_str("PO")
    start_receive(mut worker, mut a, false)
    worker.push_str("T /a")
    a.push_bytes(worker.view_of())
    finish_receive(mut worker, mut a)
    start_receive(mut worker, mut b, false)
    worker.push_str("ST /b")
    start_receive(mut other, mut a, false)
    assert std.bytes.eq(worker.view_of(), b"POST /b")
    assert std.bytes.eq(other.view_of(), b"GET /a")
    // A failed visit must not leave bytes for the next guest.
    finish_receive(mut worker, mut b)
    // The new prefix follows a request that has been consumed.
    other.clear()
    other.push_str("HE")
    a.push_bytes(other.view_of())
    finish_receive(mut other, mut a)
    start_receive(mut worker, mut a, false)
    assert std.bytes.eq(worker.view_of(), b"HE")
}

test "upload" {
    let visit = Visit {}
    let head = std.bytes.Bytes.new()
    head.push_str("headerconsumed")
    let current = std.bytes.Bytes.new()
    current.push_str("remaining")
    keep_request(mut visit, mut head, 6, current)
    let rx = std.bytes.Bytes.new()
    start_receive(mut rx, mut visit.head, true)
    assert std.bytes.eq(rx.view_of(), b"headerremaining")
    assert visit.head.cap() == 0
}

test "edges" {
"""


READ = r"""
priv enum Next { Request, End, Parked }

priv fn visits(reuse: bool, block: bool) -> u64 needs { std.sys.Net } fails { std.sys.IoError } {
    let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
    defer { std.sys.Net.close(move fd) ?? () }
    let port = std.sys.Net.local_port(fd) ?? 0
    let client = std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None)?
    defer { std.sys.Net.close(move client) ?? () }
    let peer = std.sys.Net.accept_nonblocking(fd)?
    defer { std.sys.Net.close(move peer) ?? () }
    let saved = std.bytes.Bytes.new()
    saved.push_str("G")
    let rx = std.bytes.Bytes.new()
    let grows: u64 = 0
    let suffix = std.bytes.Bytes.new()
    if block {
        for _ in 0..IO_BLOCK_BYTES { suffix.push_byte(65) }
    } else { suffix.push_bytes(b"ET /a HTTP/1.1\r\nHost: example.org\r\n\r\nG") }
    let rounds: u64 = if block { 1 } else { 40 }
    for i in 0..rounds {
        if reuse { start_receive(mut rx, mut saved, false) }
        else { rx = std.mem.replace<std.bytes.Bytes>(mut saved, std.bytes.Bytes.new()) }
        if !(std.bytes.eq(rx.view_of(), b"G")) { return 99 }
        let before = rx.cap()
        if !((std.sys.Net.send_vectored2(client, suffix.view_of(), b"") ?? 0) == suffix.len()) { return 99 }
        while rx.len() <= suffix.len() {
            if !((arrived(peer, mut rx)?) is .Some(.Request)) { return 99 }
        }
        if rx.cap() > before { grows += 1 }
        if !(std.bytes.eq(rx.view_range(0, 1), b"G")) { return 99 }
        if !(std.bytes.eq(rx.view_range(1, rx.len()), suffix.view_of())) { return 99 }
        if !block {
            // Simulate consuming the request, retaining the next 'G'.
            saved.push_bytes(rx.view_range(suffix.len(), rx.len()))
        }
        if reuse { finish_receive(mut rx, mut saved) }
        else { rx = std.bytes.Bytes.new() }
    }
    grows
}

test "read growth" {
    provide { std.sys.Host } {
        assert visits(false, false)? == 40
        assert visits(true, false)? == 1
        assert visits(true, true)? == 1
    }
}
"""


def fixture():
    limit, = [s for s in test_storage.original("limits").splitlines()
              if s.startswith("priv const IO_BLOCK_BYTES:")]
    fn = test_turn.boundary.function
    idle = test_storage.original("idle")
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"ReceiveSpare.lean"],
                                   text=True).splitlines()
    if len(rows) != 18:
        raise ValueError("missing rows")
    cases = []
    for line in rows:
        cap, pending, copy, remaining = line.split()
        cases.append(f"    edge({cap}, {str(bool(int(pending))).lower()}, {str(bool(int(copy))).lower()}, {remaining})")
    return "\n".join([limit, spare.RECEIVE, fn(idle, "keep_request"), CASES, *cases, "}",
                      fn(idle, "arrived"), READ])


class Receive(unittest.TestCase):
    def test_native(self):
        code = fixture()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in (("!pending && ", ""), ("saved.cap() <= SMALL_PREFIX", "saved.len() <= SMALL_PREFIX"),
                         ("saved.clear()", ""), ("rx.clear()", ""),
                         ("rx.cap() > 2", "rx.cap() >= 2"), ("saved.cap() > 0", "saved.cap() > 512")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(assert failed|assertion_failed) in wire:(edge|switch guests|read growth)")

    def test_placement(self):
        app = spare.application(reply_spare.application(test_storage.original("application")))
        workers = spare.workers(reply_spare.workers(test_storage.original("shutdown")))
        self.assertEqual(workers.count("move guest, mut spare, mut rx)"), 2)
        self.assertIn("?? ()\n    finish_receive(mut rx, mut visit.head)", workers)
        self.assertLess(app.index("start_receive(mut rx"), app.index("take_waiting(mut visit)"))
        self.assertIn("if i == first { rx.len() }", app)
        self.assertIn("visit.head.push_bytes(rx.view_of())", test_storage.original("idle"))

    def test_recorded(self):
        passes, late, floors, near = [], 0, 0, []
        samples = []
        for suffix, reverse in (("", False), ("-reverse", True)):
            path = HERE / f"rx-split{suffix}.jsonl.gz"
            with redirect_stdout(StringIO()):
                pins = vacancy_gate.public.pins(vacancy_gate.RECEIVE)
                self.assertEqual(vacancy_gate.dispatch.replay(path, reverse, pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            passes.append(sum(r["passed"] for r in rows))
            for row in rows:
                if "trace" in row:
                    samples.append(cutoff.inspect(row))
                if row["passed"] or "trace" not in row:
                    continue
                trace = row["trace"]
                parts = vacancy_gate.dispatch.path(trace)
                floors += parts["floor"] >= 10**9
                if parts["elapsed"] - parts["tail"] >= 10**9:
                    late += 1
                    continue
                owner, = (c for c in trace["clients"] if c.get("announced"))
                self.assertEqual(owner["announced"], [40])
                self.assertEqual(owner["reconnected"][0][0], 40)
                start = trace["waiter"]["start"]
                near.append((owner["verified"][-1]-start, owner["replies"][-1]-start, parts["elapsed"]))
        cutoff.cross_check(samples)
        self.assertEqual(sorted(lost for _, lost in samples if lost), [9, 14, 20, 23, 34, 35, 36])
        self.assertEqual(passes, [4, 5])
        self.assertEqual((late, floors), (7, 2))
        self.assertEqual(near, [(999506017, 1000175896, 1000271357)])
