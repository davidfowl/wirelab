"""Compare Lean decisions to Blood, then race a helper at the lock boundary."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import floating, local_pop, test_relay, test_storage, test_turn
from ..switch_build import change


def fixture():
    room = test_storage.original("room")
    fn = test_turn.boundary.function
    quick, = (line for line in room.splitlines() if line.startswith("priv const QUICK_NS:"))
    fields = """aside: std.sync.Mutex<Option<Watch>>,
    since: std.sync.Atomic<u64>, cost: std.sync.Atomic<u64>,
    asleep: std.sync.Atomic<bool>, dog: std.sync.Mutex<Option<std.sys.Waker>>"""
    pre = change(test_relay.FIXTURE, "due: Vec<Guest> }", "due: Vec<Guest>, offers: u64 }")
    pre = change(pre, "Watch { due }", "Watch { due, .. }")
    pre = change(pre, "aside: std.sync.Mutex<Option<Watch>>", fields)
    return "\n".join([quick, pre, fn(room, "pop_due"), fn(room, "take_up"),
                      fn(test_storage.original("shutdown"), "release_wake"),
                      fn(test_relay.source(), "borrow_ready"), local_pop.LOCAL])


CASES = """
priv fn make_case(cost: u64, offers: u64) -> Acceptor {
    let due = Vec.new_linear<Guest>()
    for i in 0..2 { due.push_linear(Guest { tag: i }) }
    let watch = Watch { due: move due, offers }
    Acceptor { room: Room {
        aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)),
        since: std.sync.Atomic.new<u64>(0), cost: std.sync.Atomic.new<u64>(cost),
        asleep: std.sync.Atomic.new<bool>(true),
        dog: std.sync.Mutex.new<Option<std.sys.Waker>>(.None)
    } }
}

priv fn finish(move listener: Acceptor) {
    let Acceptor { room } = move listener
    let Room { aside, dog, .. } = move room
    release_wake(std.sync.Mutex.into_inner(move dog))
    let rest = std.sync.Mutex.into_inner(move aside)
    if move rest is .Some(watch) { drop_watch(move watch) }
}

priv fn check_next(listener: Acceptor, visible: bool) needs { std.sys.Net } {
    let (next, left) = borrow_ready(listener)
    if move next is .Some(guest) {
        let Guest { tag } = move guest
        assert visible && tag == 0
    } else { assert !visible }
    assert left == 0
}

priv fn whole(move item: LocalWork) {
    match move item {
        .Own(watch) => drop_watch(move watch),
        .GuestReady(guest) => { let Guest { .. } = move guest
                                assert false },
        .Away => assert false,
    }
}

test "local" {
    provide { std.sys.Host } {
        let prior = make_case(50000, 0)
        defer finish(move prior)
        let held = take_up(prior)
        check_next(prior, false)
        if move held is .Some(watch) { drop_watch(move watch) } else { assert false }

        let current = make_case(50000, 0)
        defer finish(move current)
        let found = local_work(current)
        check_next(current, true)
        match move found {
            .GuestReady(guest) => { let Guest { tag } = move guest
                                    assert tag == 1 },
            .Own(watch) => { drop_watch(move watch)
                             assert false },
            .Away => assert false,
        }
        assert current.room.since.load(.SeqCst) != 0
        assert !current.room.asleep.load(.SeqCst)
        whole(local_work(current))
        assert current.room.since.load(.SeqCst) == 0
        match (local_work(current)) {
            .Away => {},
            item => { whole(move item)
                      assert false },
        }
        let slow = make_case(50001, 0)
        defer finish(move slow)
        whole(local_work(slow))
        let pending = make_case(0, 1)
        defer finish(move pending)
        whole(local_work(pending))
    }
}
"""


class Pop(unittest.TestCase):
    def test_donor_wiring(self):
        def validate(src):
            donor = src.split("priv fn donor<")[1]
            self.assertEqual(donor.count("match (local_work(listener))"), 1)
            self.assertNotIn("take_up(listener)", donor)
            self.assertIn(".GuestReady(ready) => Step.Serve(move ready)", donor)
            self.assertIn(".Own(watch) => with_hints(listener, options, control, move watch,", donor)
            self.assertIn(".Away => without_watch(listener)", donor)
            self.assertEqual(donor.count("visit_guest(listener, options, app, control, budget, move guest)"), 1)

        for marked in (False, True):
            generated = []

            def emit(*args, **kwargs):
                generated.append(floating.workers(test_storage.original("shutdown")))

            with patch.object(floating.build, "build", emit):
                local_pop.build(Path("unused"), marked)
            src, = generated
            validate(src)
            for old, new in (("match (local_work(listener))", "match (take_up(listener))"),
                             ("Step.Serve(move ready)", "Step.Again")):
                with self.assertRaises(AssertionError):
                    validate(change(src, old, new))

    def test_delivery(self):
        arm = test_turn.boundary.function(test_storage.original("shutdown"), "arm_poller")
        source = "\n".join(["namespace wire", fixture(), arm, CASES.split('test "local"')[0], """
pub fn main() -> u8 fails { std.sys.IoError } {
    provide { std.sys.Host } {
        let poll = std.sys.Poll.open()?
        defer { let _ = try std.sys.Poll.close(mut poll) }
        let listener = make_case(50000, 0)
        defer finish(move listener)
        arm_poller(listener.room.dog, mut poll)?
        match (local_work(listener)) {
            .GuestReady(guest) => { let Guest { .. } = move guest },
            item => { whole(move item)
                      return 2 },
        }
        let events: Vec<std.sys.PollEvent> = []
        let _ = std.sys.Poll.wait(mut poll, mut events, .Some(0))?
        for i in 0..events.len() {
            if events[i].token == std.sys.WAKE_TOKEN { return 0 }
        }
        3
    }
}
"""])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = test_turn.spacing.ROOT / "src/blood/package.blood"
            (root / "package.blood").write_bytes(package.read_bytes())
            for name, text, expected in (("original", source, 0),
                                         ("muted", change(source, "handle.wake()", ""), 3)):
                (root / "main.blood").write_text(text)
                result = subprocess.run(["blood", "build", "-o", root/name], cwd=root,
                                        timeout=90, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(subprocess.run([root/name], cwd=root, timeout=5).returncode, expected)

    def test_lock(self):
        program = fixture() + CASES
        status, log = test_storage.native(program)
        self.assertEqual(status, 0, log)
        for old, new in (("now, .SeqCst", "0, .SeqCst"),
                         ("wake &&", "false &&"), ("pending == 0", "pending <= 1")):
            status, log = test_storage.native(change(program, old, new))
            self.assertEqual(status, 1, log)
            error = "assertion_failed in wire:whole" if old == "pending == 0" else "assert failed in wire:local"
            self.assertIn(error, log)

    def test_policy(self):
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                        Path(__file__).with_name("LocalPop.lean")], text=True)
        checks = []
        for line in rows.splitlines():
            cost, pending, ready, expected = line.split()
            checks.append(f"    assert quick_local({cost}, {pending}, {ready}) == {expected}")
        self.assertEqual(len(checks), 48)
        program = fixture() + 'test "quick" {\n' + "\n".join(checks) + "\n}\n"
        status, log = test_storage.native(program)
        self.assertEqual(status, 0, log)
        status, log = test_storage.native(change(program, "<= QUICK_NS", "< QUICK_NS"))
        self.assertEqual(status, 1, log)
        self.assertIn("assert failed in wire:quick", log)
