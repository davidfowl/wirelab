"""Compile the real Blood wake path and check delivery before a poll."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import quiet_table, test_quiet_table, test_storage, test_turn


MAIN = """
priv struct Room {
    waiting: std.sync.Atomic<bool>,
    bell: std.sync.Mutex<Option<std.sys.Waker>>,
}

priv struct Listener { room: Room }

pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let poll = std.sys.Poll.open()?
        defer { let _ = try std.sys.Poll.close(mut poll) }
        let listener = Listener { room: Room {
            waiting: std.sync.Atomic.new<bool>(false),
            bell: std.sync.Mutex.new<Option<std.sys.Waker>>(.None),
        } }
        defer {
            let Listener { room } = move listener
            let Room { bell, .. } = move room
            release_wake(std.sync.Mutex.into_inner(move bell))
        }
        arm_poller(listener.room.bell, mut poll)?
        let events: Vec<std.sys.PollEvent> = []
        listener.room.waiting.store(true, .SeqCst)
        if probe_table(true, 0) { return 2 }
        let call = wake_table(true, true, 0, 1)
        GUARD
        let _ = std.sys.Poll.wait(mut poll, mut events, .Some(0))?
        for i in 0..events.len() {
            if events[i].token == std.sys.WAKE_TOKEN { return 0 }
        }
        3
    }
}
"""


def program():
    function = test_turn.boundary.function
    room, shutdown = test_quiet_table.source(), test_storage.original("shutdown")
    put = function(room, "put_back")
    guard = put[put.index("if call &&"):put.index("    if move again")]
    return "\n".join(["namespace wire", function(room, "ring"), function(shutdown, "arm_poller"),
                      function(shutdown, "release_wake"), function(room, "probe_table"),
                      function(room, "wake_table"), MAIN.replace("GUARD", guard)])


class Bell(unittest.TestCase):
    def test_sticky(self):
        code = program()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.blood").write_bytes((test_turn.spacing.ROOT / "src/blood/package.blood").read_bytes())
            for name, src, expected in (
                    ("good", code, 0),
                    ("muted", quiet_table.change(code, "&& listener.room.waiting.load(.SeqCst)",
                                                  "&& listener.room.waiting.load(.SeqCst) && false"), 3),
                    ("absent", quiet_table.change(code, "handle.wake()", ""), 3)):
                with self.subTest(name=name):
                    (root / "main.blood").write_text(src)
                    result = subprocess.run(["blood", "build", "-o", root/name], cwd=root, timeout=90,
                                            text=True, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertEqual(subprocess.run([root/name], cwd=root, timeout=5).returncode, expected)
