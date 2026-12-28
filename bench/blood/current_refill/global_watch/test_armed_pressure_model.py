"""Check the emitted armed watch and a socket-free poller teardown."""
import unittest
from unittest.mock import patch

from . import armed_pressure, pressure, test_armed_move_native as original, test_storage, test_turn
from ..switch_build import change

fn = test_turn.boundary.function


def emitted():
    with patch.object(original, "armed_move", armed_pressure):
        return original.emitted()


def teardown(src):
    # Exercise drop_watch with an actual poller and wake registration.
    # Expose both the close result and the final ownership of the option.
    release = change(fn(src, "release_pressure"), "std.sys.Poll.close(mut own) ?? ()",
                     "let result = try std.sys.Poll.close(mut own)\n        assert result is .Ok(_)")
    drop = change(fn(src, "drop_watch"), "    let Watch { due, .. } = move watch",
                  "    let cleared = watch.pressure is .None\n    let Watch { due, .. } = move watch")
    drop = change(drop, "\n}", "\n    assert cleared\n}")
    return "\n".join(["""
priv linear struct Guest { place: u64 }
priv fn drop_guest(move guest: Guest) { let Guest { .. } = move guest }
priv linear struct Watch {
    pressure: Option<std.sys.Poller> = .None,
    due: Vec<Guest>,
}
""", release, drop, """
test "discard armed watch" {
    provide { std.sys.Host } {
        let poll = std.sys.Poll.open()?
        let wake = poll.waker(std.sys.WAKE_TOKEN)?
        wake.wake()
        wake.release()
        drop_watch(Watch { pressure: .Some(move poll), due: Vec.new_linear<Guest>() })
        drop_watch(Watch { due: Vec.new_linear<Guest>() })
    }
}
"""])


class ArmedPressure(unittest.TestCase):
    def check_scope(self, base, src):
        for name in ("elect", "reserve_turn", "accept_some", "give_up", "put_back",
                     "check_clock", "publish_in", "offer_slot"):
            self.assertEqual(fn(src, name), fn(base, name), name)

        query = "waiting_peer(listener, mut state)"
        self.assertEqual(src.count(query), 2)
        for name, steps in (
            ("grouped_room", [query, "listener.room.table.with", "coordinated("]),
            ("coordinated", ["history(dir)", query, "reserve_turn(", "give_up(", "finish_turn("]),
            ("waiting_peer", ["listener.socket.with", "move saved", "Poll.open()",
                              "Poll.register_fd", "Interest.of(.Readable)", "Poll.close(",
                              "state.reports.clear()", "Poll.wait(mut own, mut state.reports, .Some(0))",
                              "state.pressure = .Some(own)", "count > 0"]),
            ("release_pressure", ["mut state.pressure, .None", "Poll.close(mut own)"]),
            ("keep_watch", ["release_pressure(mut state)", "unlisten(", "hand_back("]),
            ("close_watch", ["release_pressure(mut watch)", "move watch\n", "hand_back("]),
            ("drop_watch", ["release_pressure(mut watch)", "move watch\n"]),
        ):
            body = fn(src, name)
            offsets = [body.find(step) for step in steps]
            self.assertTrue(min(offsets) >= 0 and offsets == sorted(offsets), name)
        probe = fn(src, "waiting_peer")
        self.assertNotIn(".Edge", probe)
        self.assertEqual(probe.count("return queued(current) ?? false"), 2)

    def test_composition(self):
        base, src = original.emitted(), emitted()
        self.assertEqual(src, armed_pressure.on_drop(pressure.reuse(base)))
        self.check_scope(base, src)
        for before, after in (
            ("let queued = waiting_peer(listener, mut state)", "let queued = true"),
            ("state.reports.clear()", ""),
            ("std.sys.Interest.of(.Readable))) is .Err(_)",
             "std.sys.Interest.of(.Readable).with(.Edge))) is .Err(_)"),
            ("if released > turn.moved", "if false"),
            ("    release_pressure(mut state)", ""),
        ):
            with self.subTest(before=before), self.assertRaises(AssertionError):
                self.check_scope(base, change(src, before, after))

    def test_discard(self):
        code = teardown(emitted())
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=1 passed=1 failed=0", log)
        status, log = test_storage.native(change(code, "    release_pressure(mut watch)", ""))
        self.assertEqual(status, 1, log)
        self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:drop_watch\b")
