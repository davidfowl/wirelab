"""Exercise both sides of the native watchdog park with a real poll wake."""
from pathlib import Path
import subprocess
import unittest

from . import guard_park, test_natural_vacancy as fixture, test_storage, test_turn
from ..switch_build import change

FN = test_turn.boundary.function
TYPES = """
priv linear struct Watch { stamp: u64 }
priv struct Room {
    aside: std.sync.Mutex<Option<Watch>>,
    since: std.sync.Atomic<u64>,
    asleep: std.sync.Atomic<bool>,
    dog: std.sync.Mutex<Option<std.sys.Waker>>,
    over: std.sync.WaitFlag,
}
priv struct Acceptor { room: Room }
priv fn drop_watch(move watch: Watch) {
    let Watch { .. } = move watch
}
priv fn finish(move listener: Acceptor) {
    let Acceptor { room } = move listener
    let Room { aside, dog, .. } = move room
    release_wake(std.sync.Mutex.into_inner(move dog))
    let left = std.sync.Mutex.into_inner(move aside)
    if move left is .Some(watch) { drop_watch(move watch) }
}
"""
BEGIN = """
priv fn probe(mode: u64, expected: u64) needs { std.sys.Net, std.sys.Poll } fails { std.sys.IoError } {
    let listener = Acceptor { room: Room {
        aside: std.sync.Mutex.new<Option<Watch>>(.None),
        since: std.sync.Atomic.new<u64>(0),
        asleep: std.sync.Atomic.new<bool>(false),
        dog: std.sync.Mutex.new<Option<std.sys.Waker>>(.None),
        over: std.sync.WaitFlag.new(),
    } }
    defer finish(move listener)
    let timers: u64 = 0
    let waits: u64 = 0
    let notified: u64 = 0
"""
END = """
        if attempted { break }
    }
    check_park(timers == expected, waits == if mode < 3 { 0 } else { 1 },
               waits == notified, !listener.room.asleep.load(.SeqCst))
}

priv fn check_park(timers: bool, waited: bool, woke: bool, cleared: bool) {
    assert timers
    assert waited
    assert woke
    assert cleared
}

test "guard" {
    provide { std.sys.Host } {
        for mode in 0..6 { probe(mode, EXPECTED)? }
    }
}
"""


def source():
    return guard_park.prefix_mirror.skip(fixture.nv.recheck(fixture.source()))


def watch_ns(src):
    line, = (s for s in src.splitlines() if s.startswith("priv const WATCH_NS:"))
    return line


def program(src, expected):
    shutdown = test_storage.original("shutdown")
    fn = FN(src, "guard_open")
    init = fn[fn.index("    let poll ="):fn.index("    let offered:")]
    loop = fn[fn.index("        let since ="):fn.index("        let now =")]
    # A zero initial stamp bypasses the takeover branch. Leave the
    # handshake unchanged and force the gaps on one thread.
    sleep = fn[fn.index("            continue\n        }\n") + len("            continue\n        }\n"):]
    sleep = sleep.removesuffix("\n    }\n}")
    publish = "set_aside(listener, Watch { stamp: 1 }, 1)"
    close = FN(src, "close_watch")
    stop = close[close.index("    listener.room.over.notify_all()"):close.index("    std.sync.Channel.close(")]
    arm = "            listener.room.asleep.store(true, .SeqCst)"
    sleep = change(sleep, arm, """            attempted = true
            if mode == 0 { """ + publish + " }\n" + arm + """
            if mode == 1 { """ + publish + """ }
            if mode == 2 {
""" + stop + """            }""")
    sleep = change(sleep, "let _ = std.sys.Poll.wait(mut poll, mut events, .None)?", """
                waits += 1
                if mode == 3 { """ + publish + """ }
                if mode == 4 {
""" + stop + """                }
                if mode == 5 {
                    """ + publish + """
                    if take_up(listener) is .Some(first) { drop_watch(move first) }
                    set_aside(listener, Watch { stamp: 2 }, 2)
                }
                // Cap the wait for the broken controls. A timeout never passes.
                notified = std.sys.Poll.wait(mut poll, mut events, .Some(100000000))?
            """)
    sleep = change(sleep, "let _ = std.sys.Poll.wait(mut poll, mut events, .Some(WATCH_NS))?",
                   "timers += 1\n            let _ = std.sys.Poll.wait(mut poll, mut events, .Some(WATCH_NS))?")
    return "\n".join([TYPES, watch_ns(src), FN(shutdown, "arm_poller"), FN(shutdown, "release_wake"),
                      FN(src, "set_aside"), FN(src, "take_up"), BEGIN, init,
                      "    for _ in 0..8 {\n        let attempted = false", loop, sleep,
                      END.replace("EXPECTED", str(expected))])


class GuardPark(unittest.TestCase):
    def test_wakes(self):
        old = source()
        new = guard_park.park(old)
        for src, expected in ((old, 4), (new, 0)):
            status, log = test_storage.native(program(src, expected))
            self.assertEqual(status, 0, log)

    def test_controls(self):
        old = source()
        new = guard_park.park(old)
        check = "listener.room.since.load(.SeqCst) == 0 && !listener.room.over.is_set()"
        for variant, reason in ((old, "timers"),
                                (change(new, check, "!listener.room.over.is_set()"), "waited"),
                                (change(new, check, "listener.room.since.load(.SeqCst) == 0"), "waited"),
                                (change(new, "if now != 0 && listener.room.asleep.swap",
                                        "if now == 0 && listener.room.asleep.swap"), "woke")):
            code = program(variant, 0)
            status, log = test_storage.native(code)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_park", log)
            line, = [n for n, s in enumerate(code.splitlines(), 1) if s.strip() == "assert " + reason]
            self.assertIn(f"scratch.blood:{line}", log)

    def test_clock(self):
        src = guard_park.park(source())
        body = FN(src, "guard_open")
        due, = [s.strip() for s in body.splitlines() if "now >= since" in s]
        idle, = [s.strip() for s in body.splitlines() if s.strip().startswith("if since == 0")]
        self.assertIn("std.sys.Poll.wait(mut poll, mut events, .Some(WATCH_NS))", body)
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("GuardPark.lean")], text=True).splitlines()
        self.assertEqual(len(rows), 12)
        lines = [watch_ns(src), "priv fn action(since: u64, now: u64) -> u64 {",
                 due + " return 2 }", idle + " return 0 }", "1", "}", 'test "clock" {']
        for line in rows:
            stamp, now, expected = line.split()
            lines.append(f"    assert action({stamp}, {now}) == {expected}")
        code = "\n".join(lines + ["}"])
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        status, log = test_storage.native(change(code, "now >=", "now >"))
        self.assertEqual(status, 1, log)
        self.assertIn("wire:clock", log)
