"""Can four real Blood receivers enter service before any of them return?"""
import unittest

from . import direct_guest, test_direct_guest, test_fanout, test_storage, test_turn
from ..switch_build import change


FIXTURE = """
priv struct Acceptor { room: u64 }
priv struct ServerOptions { arrived: std.sync.Latch }
priv struct Shutdown {}
priv struct Probe {
    tid: std.sync.Atomic<u64>,
    seat: std.sync.Atomic<u64>,
}

priv fn borrow_ready(listener: Acceptor) -> Option<Guest> { .None }

priv fn visit_guest(listener: Acceptor, options: ServerOptions, app: Probe, control: Shutdown, budget: std.sync.Semaphore, move guest: Guest) {
    let Guest { place } = move guest
    app.tid.store(std.perf.thread_id(), .SeqCst)
    options.arrived.count_down()
    if options.arrived.wait_timeout(std.time.millis(1000)) && listener.room == 3 {
        app.seat.store(place, .SeqCst)
    }
}
"""


def program():
    src = direct_guest.workers(test_fanout.source())
    fn = test_turn.boundary.function
    # Specialize the handler parameter. Both function bodies stay intact.
    workers = src[src.index("priv fn help_here<"):src.index("priv fn section(")]
    workers = workers.replace("<H: ?Discard + Handler + std.Shareable>", "").replace("app: H", "app: Probe")
    lines = [test_direct_guest.TYPES, FIXTURE, fn(test_storage.original("room"), "pop_due"),
             fn(src, "restore_guest"), fn(src, "offers"), fn(src, "fan"), workers,
             """test "four visits" {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let state = Watch { due: Vec.new_linear<Guest>() }
        for place in 1..32 { state.due.push_linear(Guest { place }) }
        let options = ServerOptions { arrived: std.sync.Latch.new(4) }
        let budget = std.sync.Semaphore.new(4)"""]
    for i, room in enumerate("abcd"):
        lines.append(f"""        let {room} = Acceptor {{ room: {i} }}
        let box{i} = std.sync.Channel.new<Transfer>(1)
        let probe{i} = Probe {{ tid: std.sync.Atomic.new<u64>(0), seat: std.sync.Atomic.new<u64>(0) }}""")
    lines.append("        scope {")
    for i in range(4):
        lines.append(f"            let h{i} = fork {{ helper(a, b, c, d, options, probe{i}, Shutdown {{}}, budget, box{i}) }}")
    lines.append(f"            fan(mut state, {test_fanout.channels(src, 3)}, 3, offers(32))")
    for i in range(4):
        lines.append(f"            std.sync.Channel.close(box{i})")
    for i in range(4):
        lines.append(f"            std.tasks.Task.join_ok(move h{i})")
    lines.append("        }")
    for i in range(4):
        lines.append(f"        std.sync.Channel.close_drain(move box{i}) {{ move item => dispose(move item) }}")
    lines.append("""        let Watch { due } = move state
        due.drain_with { move guest => let Guest { .. } = move guest }""")
    for i, seat in enumerate((30, 29, 28, 31)):
        lines.append(f"        assert probe{i}.seat.load(.SeqCst) == {seat}")
        for j in range(i):
            lines.append(f"        assert probe{i}.tid.load(.SeqCst) != probe{j}.tid.load(.SeqCst)")
    return "\n".join(lines + ["    }", "}"])


class Threads(unittest.TestCase):
    def test_meet(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new, target in (
            ("3, offers(32))", "3, 3)", "assert probe0.seat"),
            ("std.perf.thread_id()", "1", "assert probe1.tid"),
        ):
            with self.subTest(target=target):
                broken = change(code, old, new)
                status, log = test_storage.native(broken)
                self.assertEqual(status, 1, log)
                self.assertIn("assert failed in wire:four visits", log)
                line, = [n for n, text in enumerate(broken.splitlines(), 1) if target in text]
                self.assertIn(f"scratch.blood:{line}", log)
