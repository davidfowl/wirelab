"""Exercise both observations of a real loopback queue with the extracted probe."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from ..check_window import boundary
from ..switch_build import change, spacing


TYPES = """
priv struct Acceptor {
    socket: std.sync.Mutex<Option<std.os.Fd>>,
}

priv linear struct Watch {
    pressure: Option<std.sys.Poller> = .None,
    reports: Vec<std.sys.PollEvent> = [],
}
"""

CASES = """
priv fn observe(listener: Acceptor, mut state: Watch) needs { std.sys.Net, std.sys.Poll } {
    assert waiting_peer(listener, mut state)
    // The same client is still queued at the second observation.
    assert waiting_peer(listener, mut state) // held
    let accepted = listener.socket.with { current => try accept_one(current) }
    let .Ok(some) = move accepted else { assert false
        return }
    let .Some(peer) = move some else { assert false
        return }
    // Both ends are open, but the listener queue is now empty.
    let empty = !waiting_peer(listener, mut state)
    std.sys.Net.close(move peer) ?? ()
    assert empty // consumed
}

priv fn arrival(listener: Acceptor, mut state: Watch, port: u16) needs { std.sys.Net, std.sys.Poll } {
    let .Ok(client) = try std.sys.Net.connect(std.sys.SocketAddr.localhost(port), .None) else {
        assert false
        return
    }
    observe(listener, mut state)
    std.sys.Net.close(move client) ?? ()
}

test "observe the queue again before retirement" {
    provide { std.sys.Host } {
        let fd = std.sys.Net.listen(std.sys.SocketAddr.localhost(0), std.sys.ListenOptions {})?
        let port = std.sys.Net.local_port(fd) ?? 0
        let listener = Acceptor { socket: std.sync.Mutex.new<Option<std.os.Fd>>(.Some(move fd)) }
        let state = Watch {}
        assert port != 0
        assert !waiting_peer(listener, mut state)
        assert state.pressure is .Some(_)
        for _ in 0..2 { arrival(listener, mut state, port) }
        release_pressure(mut state)
        let Watch { pressure, .. } = move state
        let socket = std.sync.Mutex.into_inner(move listener.socket)
        if move socket is .Some(old) { std.sys.Net.close(move old) ?? () }
        assert pressure is .None
    }
}
"""


def extract(file, function):
    source = subprocess.check_output(["git", "show", f"{spacing.BASE}:src/blood/{file}.blood"],
                                     cwd=spacing.ROOT, text=True)
    return boundary.function(source, function)


class Pressure(unittest.TestCase):
    def check_probe(self, before=None, after=None, failure=None):
        probe = Path(__file__).with_name("pressure.blood.in").read_text()
        if before is not None:
            probe = change(probe, before, after)
        code = "\n".join((TYPES, extract("idle", "queued"), extract("room", "accept_one"), probe, CASES))
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            package = spacing.ROOT / "src/blood/package.blood"
            (dest / "package.blood").write_bytes(package.read_bytes())
            (dest / "observe.blood").write_text(code)
            result = subprocess.run(["blood", "test", "--engine", "native", "--release"],
                                    cwd=tmp, text=True, capture_output=True, timeout=90)
        log = result.stdout + result.stderr
        if failure is None:
            self.assertEqual(result.returncode, 0, log)
            self.assertIn("executed=1 passed=1 failed=0", log)
        else:
            [line] = [i for i, text in enumerate(code.splitlines(), 1) if text.endswith("// " + failure)]
            self.assertEqual(result.returncode, 1, log)
            self.assertIn("executed=1 passed=0 failed=1", log)
            # Blood may specialize this function for the Host provider.
            self.assertRegex(log, r"assertion_failed in wire:observe(?:#[a-f0-9]{64})?"
                             rf" at observe\.blood:{line}\b")

    def test_level(self):
        self.check_probe()

    def test_edge_loses_held_waiter(self):
        readable = "std.sys.Interest.of(.Readable)"
        self.check_probe(readable, readable + ".with(.Edge)", "held")

    def test_cached_positive_survives_accept(self):
        clear = "state.reports.clear()"
        self.check_probe(clear, "if state.reports.len() > 0 { state.pressure = .Some(own)\n"
                         "            return true }\n        " + clear, "consumed")
