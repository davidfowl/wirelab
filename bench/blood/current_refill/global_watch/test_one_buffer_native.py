"""Replay identical short writes and wakeups in both emitted delivery loops."""
import unittest

from . import one_buffer, test_storage, test_turn
from ..switch_build import change

SCRIPT = """
priv const BLOCK: u64 = 999999
priv struct Wire {
    steps: Vec<u64>,
    ready: Vec<bool>,
    polls: Vec<u64> = [],
    calls: u64 = 0,
    now: u64 = 10,
    bytes: std.bytes.Bytes = std.bytes.Bytes.new(),
}
priv struct Room {
    free: std.sync.Atomic<i64> = std.sync.Atomic.new<i64>(1),
    unsent: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),
    cleared: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),
}
priv struct Acceptor { room: Room = Room {} }
priv fn forget_space(room: Room, place: u64) {
    assert place == 7
    let _ = room.cleared.fetch_add(1, .SeqCst)
}

priv fn send_pair(mut peer: Wire, first: [u8], second: [u8]) -> u64 fails { std.sys.IoError } {
    assert second.len == 0
    if peer.calls >= peer.steps.len() { peer.calls += 1; fail std.sys.io_of(std.os.EIO, "") }
    let n = peer.steps[peer.calls]
    peer.calls += 1
    if n == BLOCK { fail std.sys.io_of(std.os.EAGAIN, "") }
    if n > first.len { fail std.sys.io_of(std.os.EIO, "") }
    peer.bytes.push_bytes(first[0..n])
    n
}

priv fn send_from(mut peer: Wire, buffer: std.bytes.Bytes, offset: u64) -> u64 fails { std.sys.IoError } {
    send_pair(mut peer, buffer.view_range(offset, buffer.len()), b"")?
}

priv fn poll_before(mut peer: Wire, write: bool, until: u64) -> bool fails { std.sys.IoError } {
    assert write && until > peer.now
    let i = peer.polls.len()
    if i >= peer.ready.len() { fail std.sys.io_of(std.os.EIO, "") }
    peer.polls.push(until)
    let more = peer.ready[i]
    peer.now = if more { peer.now + 1 } else { until }
    more
}
"""

CASES = """
// 1 complete, 2 park, 3 timeout, 4 other error. The same absolute deadline travels across resumes.
priv fn run(single: bool, mut peer: Wire, buf: std.bytes.Bytes, mut sent: u64,
            until: u64, listener: Acceptor, most: u64) -> u64 {
    let result = if single {
        try deliver_buffer(mut peer, buf, mut sent, until, listener, 7, buf.len(), most)
    } else {
        try deliver(mut peer, buf.view_of(), b"", b"", mut sent, until, listener, 7, buf.len(), most)
    }
    match result {
        .Ok(done) => if done { 1 } else { 2 },
        .Err(error) => if error.kind is .TimedOut { 3 } else { 4 },
    }
}

priv fn check(single: bool, buf: std.bytes.Bytes) {
    let peer = Wire { steps: [2, BLOCK, 1, BLOCK, BLOCK, BLOCK, BLOCK, 2, 3], ready: [false] }
    let sent: u64 = 0
    let listener = Acceptor {}
    let until: u64 = 5000010
    assert run(single, mut peer, buf, mut sent, until, listener, 8) == 2
    assert sent == 3 && peer.calls == 5 && std.bytes.eq(peer.bytes.view_of(), b"ABC")
    assert listener.room.cleared.load(.SeqCst) == 2 && listener.room.unsent.load(.SeqCst) == 8
    assert peer.polls.len() == 1 && peer.polls[0] == 1000010
    take_back(listener, 8)
    // A resumed write gets the retry, but no new initial glance.
    assert run(single, mut peer, buf, mut sent, until, listener, 8) == 2
    assert sent == 3 && peer.calls == 7 && peer.polls.len() == 1
    assert listener.room.cleared.load(.SeqCst) == 3 && listener.room.unsent.load(.SeqCst) == 8
    take_back(listener, 8)
    assert run(single, mut peer, buf, mut sent, until, listener, 8) == 1
    assert sent == 8 && peer.calls == 9 && std.bytes.eq(peer.bytes.view_of(), buf.view_of())
    assert listener.room.unsent.load(.SeqCst) == 0
    peer.now = until
    assert run(single, mut peer, buf, mut sent, until, listener, 8) == 1 && peer.calls == 9
}

priv fn retry(single: bool, buf: std.bytes.Bytes) {
    let peer = Wire { steps: [BLOCK, BLOCK, 3, BLOCK, BLOCK, 5], ready: [true, false, true] }
    let listener = Acceptor {}
    let sent: u64 = 0
    // The response is too large for this wait budget. After the short
    // poll, wait for write readiness using the original absolute deadline.
    assert run(single, mut peer, buf, mut sent, 5000010, listener, 7) == 1
    assert sent == 8 && std.bytes.eq(peer.bytes.view_of(), buf.view_of())
    assert peer.polls.len() == 3 && peer.polls[0] == 1000010 && peer.polls[1] == 1000010
    assert peer.polls[2] == 5000010 && listener.room.unsent.load(.SeqCst) == 0
}

priv fn expiry(single: bool, buf: std.bytes.Bytes) {
    let peer = Wire { steps: [2, BLOCK, BLOCK], ready: [false] }
    let listener = Acceptor {}
    let sent: u64 = 0
    assert run(single, mut peer, buf, mut sent, 700010, listener, 8) == 3
    assert sent == 2 && std.bytes.eq(peer.bytes.view_of(), b"AB")
    assert peer.polls.len() == 1 && peer.polls[0] == 700010 && listener.room.unsent.load(.SeqCst) == 0
    assert run(single, mut peer, buf, mut sent, 700010, listener, 8) == 3 && peer.calls == 3
    let zero = Wire { steps: [0, 6], ready: [] }
    assert run(single, mut zero, buf, mut sent, 700010, listener, 8) == 4
    assert zero.calls == 1 && sent == 2
}

priv fn earned(single: bool) {
    // Exactly one rate quantum earns a longer poll after the first retry.
    let peer = Wire { steps: [65536, BLOCK, BLOCK, 1], ready: [true] }
    let listener = Acceptor {}
    let sent: u64 = 0
    let large = std.bytes.Bytes.new()
    for _ in 0..65536 { large.push_byte(65) }
    large.push_byte(66)
    assert run(single, mut peer, large, mut sent, 200000010, listener, 65537) == 1
    assert sent == 65537 && std.bytes.eq(peer.bytes.view_of(), large.view_of())
    assert peer.polls.len() == 1 && peer.polls[0] == 100000010
}

test "one buffer" {
    let buf = std.bytes.Bytes.new()
    buf.push_bytes(b"ABCDEFGH")
    for i in 0..2 {
        check(i == 1, buf)
        retry(i == 1, buf)
        expiry(i == 1, buf)
        earned(i == 1)
    }
}
"""


def scripted(code):
    return (code.replace("peer: std.os.Fd", "mut peer: Wire")
            .replace(" needs { std.sys.Net, std.sys.Poll, std.sys.Clock }", "")
            .replace(" needs { std.sys.Poll, std.sys.Clock }", "")
            .replace(" needs { std.sys.Net, std.sys.Clock }", "")
            .replace(" needs { std.sys.Clock }", "")
            .replace("std.tasks.scope_cancelled() || ", "")
            .replace("std.sys.Clock.now()", "peer.now")
            .replace("require_time(until: u64)", "require_time(mut peer: Wire, until: u64)")
            .replace("require_time(until)?", "require_time(mut peer, until)?")
            .replace("std.sys.Net.send_from(peer,", "send_from(mut peer,")
            .replace("std.sys.Net.send_vectored2(peer,", "send_pair(mut peer,")
            .replace("linger_for(peer,", "linger_for(mut peer,")
            .replace("poll_before(peer,", "poll_before(mut peer,")
            .replace("wait_ready(peer,", "wait_ready(mut peer,"))


def program():
    original = test_storage.original
    fn = test_turn.boundary.function
    idle, room = original("idle"), original("room")
    # Exercise the real charge and refusal branches. No other unsent
    # replies are present, so eviction is unreachable in these cases.
    charge = fn(room, "may_wait").split("    let excess =")[0] + "    assert held <= most\n    true\n}"
    credit, = (line for line in room.splitlines() if line.startswith("priv fn take_back("))
    constants = [s for s in (idle + "\n" + original("limits")).splitlines()
                 if s.startswith(("priv const UPLOAD_", "priv const BODY_RATE_BYTES:"))]
    parts = [fn(original("request_body"), "require_time"), fn(original("transport"), "wait_ready"),
             fn(idle, "linger_for"), charge, fn(idle, "deliver"), one_buffer.specialize(idle)]
    return "\n".join([*constants, SCRIPT, credit, *map(scripted, parts), CASES])


class OneBufferNative(unittest.TestCase):
    def test_send(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        original, specialized = code.split("priv fn deliver_buffer(")
        for old, new, failed in (
                ("send_from(mut peer, buffer, sent)", "send_from(mut peer, buffer, 0)", "check"),
                ("while sent < total", "while sent <= total", "check"),
                ("sent += n", "sent += n + 1", "check"),
                ("forget_space(listener.room, place)", "sent += 1", "check"),
                ("if !looked", "if false", "check"),
                ("if sent == 0", "if true", "check"),
                ("wait_ready(mut peer, true, until)?", "wait_ready(mut peer, true, until + 1)?", "retry"),
                ("require_time(mut peer, until)?\n                if may_wait", "if may_wait", "expiry"),
                ("if n == 0", "if n > total", "expiry"),
                ("taken >= BODY_RATE_BYTES", "taken > BODY_RATE_BYTES", "earned")):
            with self.subTest(old=old):
                broken = original + "priv fn deliver_buffer(" + change(specialized, old, new)
                status, log = test_storage.native(broken)
                self.assertEqual(status, 1, log)
                self.assertRegex(log, rf"(?:assertion_failed|assert failed) in wire:{failed}\b")
