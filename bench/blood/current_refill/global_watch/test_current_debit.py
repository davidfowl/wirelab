"""Run #396's debit with the armed candidate's actual seat transitions."""
import unittest
from unittest.mock import patch

from . import build, current_main, test_armed_move_native, test_quiet_table, test_storage, test_turn
from ..switch_build import change


CASES = """
priv fn reply(place: u64, until: u64, size: u64) -> Guest {
    Guest { place, until, upload: .Some(Upload { unsent: .Some(Unsent { size }) }) }
}

test "reply debit" {
    let seats = Vec.new_linear<Option<Guest>>()
    for _ in 0..5 { seats.push_linear(.None) }
    let table = Table { seats: move seats }
    sit(mut table, Guest { place: 0, until: 1 })
    sit(mut table, Guest { place: 1, until: 2, upload: .Some(Upload { unsent: .None }) })
    sit(mut table, reply(2, 3, 0))
    sit(mut table, reply(3, 5, 11))
    sit(mut table, reply(4, 4, 7))
    // Include 23 already reserved by the worker calling for space.
    let held = std.sync.Atomic.new<u64>(41)
    assert table.candidates == 1
    release(oldest_reply(mut table, held))
    assert held.load(.SeqCst) == 34
    assert table.seats[4] is .None && table.candidates == 1
    release(oldest_reply(mut table, held))
    assert held.load(.SeqCst) == 23
    assert table.seats[3] is .None && table.candidates == 1
    release(oldest_reply(mut table, held))
    assert held.load(.SeqCst) == 23 && table.candidates == 1
    assert table.seats[1] is .Some(_) && table.seats[2] is .Some(_)
    release(stand(mut table, 0))
    assert table.candidates == 0
    let Table { seats: rest, .. } = move table
    rest.drain_with { move item => release(move item) }
}
"""


def program(src):
    stub = change(test_quiet_table.STUB, "upload: Option<u64>", "upload: Option<Upload>")
    stub = change(stub, "stamp: u64) {}", "stamp: u64, released: u64) {}")
    records = "priv struct Unsent { size: u64 }\npriv struct Upload { unsent: Option<Unsent> }"
    parts = [test_turn.boundary.function(src, name)
             for name in ("candidate_stamp", "sit", "stand", "oldest_reply")]
    return "\n".join([records, stub, *parts, CASES]).replace(" needs { std.sys.Net }", "")


class CurrentDebit(unittest.TestCase):
    def test_debit(self):
        with patch.object(build, "extract", current_main.extract):
            src = test_armed_move_native.emitted()
        self.assertIn("if listener.room.unsent.load(.SeqCst) > most { oldest_reply(mut table, listener.room.unsent) }", src)
        code = program(src)
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=1 passed=1 failed=0", log)
        for old, new in (("held.fetch_sub(size,", "held.fetch_sub(0 * size,"),
                         ("held.fetch_sub(size,", "held.fetch_sub(size + size,"),
                         ("guest.upload is .Some(_) || ", ""),
                         ("rest.size != 0", "true")):
            with self.subTest(new=new):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:reply debit\b")
