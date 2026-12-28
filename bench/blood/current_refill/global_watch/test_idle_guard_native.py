"""Check the fixed main example's emitted watchdog against Lean and real poll wakes."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import idle_guard, test_current_main, test_guard_park as park, test_storage
from ..switch_build import change


def clock_program(src, rows):
    guard = park.FN(src, "guard_open")
    sample, = [s for s in guard.splitlines() if "let now =" in s]
    due, = [s for s in guard.splitlines() if "now >= since" in s]
    idle, = [s for s in guard.splitlines() if s.strip().startswith("if since == 0")]
    timer, = [s for s in guard.splitlines() if "} else { let _ = std.sys.Poll.wait" in s]
    # Substitute effects, keeping the emitted sample, branches and timeout argument.
    sample = change(sample, "std.sys.Clock.now()", "sample(mut reads, tick)")
    timer = change(timer, "let _ = std.sys.Poll.wait(mut poll, mut events, ", "return timer(")
    timer = change(timer, ")? }", ") }")
    return "\n".join([park.watch_ns(src), """
priv fn sample(mut reads: u64, tick: u64) -> u64 {
    reads += 1
    tick
}
priv fn timer(delay: Option<u64>) -> u64 {
    if delay is .Some(ns) && ns == 1000000 { return 1 }
    3
}
priv fn action(since: u64, tick: u64) -> u64 {
    let reads: u64 = 0
""", sample, "    assert reads == if since == 0 { 0 } else { 1 }",
        due + " return 2 }", idle + " return 0", timer, "}", 'test "clock" {',
        *(f"    assert action({stamp}, {now}) == {expected}" for stamp, now, expected in rows), "}"])


class IdleGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.fixed = test_current_main.compiler_input(False)
        with patch.object(test_current_main, "port") as port:
            port.compile_host.side_effect = lambda path, store, fixed: idle_guard.compile_host(path, store)
            cls.host, cls.files = test_current_main.compiler_input(False)
        cls.room = cls.files["room.blood"].decode()

    def test_inputs(self):
        self.assertEqual(self.app, self.host)
        expected = self.fixed.copy()
        prior = expected["room.blood"].decode()
        expected["room.blood"] = idle_guard.quiet(prior).encode()
        self.assertEqual(self.files, expected)
        # Preserve the actual offer and takeover, which the clock probe stubs.
        guard = park.FN(prior, "guard_open")
        self.assertIn(guard[guard.index("if since != 0"):guard.index("            continue")],
                      park.FN(self.room, "guard_open"))
        # The native poll fixture imports these two helper bodies from the prior pin.
        for name in ("arm_poller", "release_wake"):
            self.assertEqual(park.FN(self.files["shutdown.blood"].decode(), name),
                             park.FN(test_storage.original("shutdown"), name))

    def test_clock(self):
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("GuardPark.lean")], text=True).splitlines()
        self.assertEqual(len(rows), 12)
        code = clock_program(self.room, [row.split() for row in rows])
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for before, after, name in (
            ("if since == 0 { 0 } else { sample(mut reads, tick) }", "sample(mut reads, tick)", "action"),
            ("now >=", "now >", "clock"),
            ("timer(.Some(WATCH_NS))", "timer(.None)", "clock"),
        ):
            status, log = test_storage.native(change(code, before, after))
            self.assertEqual(status, 1, log)
            self.assertIn("wire:" + name, log)

    def test_wakes(self):
        code = park.program(self.room, 0)
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        stamp = "listener.room.since.load(.SeqCst) == 0"
        stop = "!listener.room.over.is_set()"
        for mutant, reason in (
            (park.program(self.fixed["room.blood"].decode(), 0), "timers"),
            (change(code, stamp + " && " + stop, stop), "waited"),
            (change(code, stamp + " && " + stop, stamp), "waited"),
            (change(code, "if now != 0 && listener.room.asleep.swap",
                    "if now == 0 && listener.room.asleep.swap"), "woke"),
        ):
            status, log = test_storage.native(mutant)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_park", log)
            line, = [n for n, s in enumerate(mutant.splitlines(), 1) if s.strip() == "assert " + reason]
            self.assertIn(f"scratch.blood:{line}", log)
