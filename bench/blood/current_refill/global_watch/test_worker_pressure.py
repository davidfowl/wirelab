"""Bound the worker-only edit and challenge real queue observations and handback."""
import unittest

from . import public, test_storage, worker_pressure as worker
from ..check_window import boundary
from ..switch_build import change


CASES = """
priv struct Room {
    handed: std.sync.WaitFlag = std.sync.WaitFlag.new(),
}

priv struct Acceptor {
    socket: std.sync.Mutex<Option<std.os.Fd>>,
    room: Room = Room {},
    FIELD
}

priv fn registered(listener: Acceptor) -> bool {
    listener.worker_probe.with { p => p.poll is .Some(_) }
}

priv fn observe(listener: Acceptor) needs { std.sys.Net, std.sys.Poll } {
    assert worker_waiting(listener)
    assert worker_waiting(listener) // held
    let accepted = listener.socket.with { current => try accept_one(current) }
    let .Ok(some) = move accepted else { assert false
        return }
    let .Some(peer) = move some else { assert false
        return }
    // Neither side has closed but this client is no longer queued.
    let empty = !worker_waiting(listener)
    std.sys.Net.close(move peer) ?? ()
    assert empty // drained
}

priv fn retire(listener: Acceptor) needs { std.sys.Net, std.sys.Poll } {
    assert worker_waiting(listener)
    hand_back(listener)
    assert listener.room.handed.is_set()
    assert !registered(listener) // released
    assert !worker_waiting(listener)
    hand_back(listener)
    assert !registered(listener)
}

priv fn arrival(listener: Acceptor, port: u16, last: bool) needs { std.sys.Net, std.sys.Poll } {
    let .Ok(client) = try std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None) else {
        assert false
        return
    }
    if last { retire(listener) } else { observe(listener) }
    std.sys.Net.close(move client) ?? ()
}

test "worker probe across two accepts and a queued handback" {
    provide { std.sys.Host } {
        let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
        let port = std.sys.Net.local_port(fd) ?? 0
        let listener = Acceptor { socket: std.sync.Mutex.new<Option<std.os.Fd>>(.Some(move fd)) }
        assert port != 0
        assert !registered(listener)
        assert !worker_waiting(listener)
        assert registered(listener)
        for i in 0..3 { arrival(listener, port, i == 2) }
        release_listener(move listener)
    }
}

test "final release without handback" {
    provide { std.sys.Host } {
        let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
        let listener = Acceptor { socket: std.sync.Mutex.new<Option<std.os.Fd>>(.Some(move fd)) }
        assert !worker_waiting(listener)
        assert registered(listener)
        release_listener(move listener)
    }
}
"""


def fixture():
    fn = boundary.function
    room = worker.room(test_storage.original("room"))
    shutdown = worker.shutdown(test_storage.original("shutdown"))
    # Retain both probe and socket cleanup. The miniature acceptor has no
    # address map, peer seats or task queues to clean up after the socket.
    release = fn(shutdown, "Acceptor.release").split("    let Room {")[0]
    release = change(release, "Acceptor.release(", "release_listener(")
    release = change(release, "    let _ = std.sync.Mutex.into_inner(move listener.addresses)\n", "")
    release += "    assert probe.poll is .None\n}"
    return "\n".join((CASES.replace("FIELD", worker.FIELD), fn(test_storage.original("idle"), "queued"),
                      fn(room, "accept_one"), fn(room, "hand_back"), release,
                      room[room.index("priv struct WorkerProbe {"):]))


class WorkerPressure(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(worker.WATCH, public.PRESSURE)
        self.assertNotEqual(worker.WATCH, worker.WORKER)
        source = test_storage.original("idle")
        self.assertEqual(worker.idle(source).replace("!worker_waiting(listener)", "!has_queued_peer(listener)"),
                         source)
        sample = boundary.function(fixture(), "worker_waiting")
        self.assertLess(sample.index("listener.socket.with"), sample.index("listener.worker_probe.with"))
        self.assertNotIn("table", sample)

    def test_native(self):
        src = fixture()
        status, log = test_storage.native(src)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=2 passed=2 failed=0", log)

    def test_registration_count(self):
        # A fresh poller every time also gives correct answers. Count the
        # successful setup path and fresh waits in a separate native build.
        src = change(fixture(), "priv struct WorkerProbe {", """priv struct WorkerProbe {
    setups: u64 = 0,
    waits: u64 = 0,""")
        src = change(src, "        poll\n    }\n    probe.reports.clear()",
                     "        probe.setups += 1\n        poll\n    }\n    probe.reports.clear()")
        src = change(src, "    let count = std.sys.Poll.wait(mut own,",
                     "    probe.waits += 1\n    let count = std.sys.Poll.wait(mut own,")
        src = change(src, "    assert !registered(listener) // released", """    assert !registered(listener)
    let (setups, waits) = listener.worker_probe.with { p => (p.setups, p.waits) }
    assert waits == 8
    assert setups == 1 // reuse""")
        status, log = test_storage.native(src)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=2 passed=2 failed=0", log)
        opening = "    let .Some(fd) = current else { return false }\n    let saved"
        broken = change(src, opening, "    release_worker_probe(mut probe)\n" + opening)
        self.expect_trap(broken, "reuse")

    def expect_trap(self, broken, marker):
        status, log = test_storage.native(broken)
        [line] = [n for n, text in enumerate(broken.splitlines(), 1) if text.endswith("// " + marker)]
        self.assertEqual(status, 1, log)
        self.assertIn("executed=2 passed=1 failed=1", log)
        self.assertRegex(log, r"assertion_failed in wire:(?:observe|retire)(?:#[a-f0-9]{64})?"
                         rf" at scratch\.blood:{line}\b")

    def test_controls(self):
        src = fixture()
        readable = "std.sys.Interest.of(.Readable))) is .Err"
        current = "    let .Some(fd) = current else { return false }\n    let saved"
        for old, new, marker in (
            (readable, readable.replace("(.Readable)", "(.Readable).with(.Edge)"), "held"),
            (current, "    if probe.reports.len() != 0 { return true }\n" + current, "drained"),
            ("listener.worker_probe.with { probe => release_worker_probe(mut probe) }", "", "released"),
        ):
            with self.subTest(marker=marker):
                self.expect_trap(change(src, old, new), marker)
