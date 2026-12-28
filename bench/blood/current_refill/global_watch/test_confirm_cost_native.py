"""Check the actual Blood estimator, including quantization and a second slow sample."""
from itertools import product
from pathlib import Path
import subprocess
import unittest

from . import confirm_cost, test_storage, test_turn
from ..switch_build import change


def program():
    room = confirm_cost.update(test_storage.original("room"))
    constants = [line for line in room.splitlines() if line.startswith(("priv const QUICK_NS:",
                                                                       "priv const SLOWEST_NS:"))]
    args = list(product((0, 1, 30000, 49999, 50000, 50001, 400000, 400007),
                        (0, 49999, 50000, 50007, 50008, 190000, 190008, 400000, 400008, 900000)))
    results = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                       Path(__file__).with_name("ConfirmCost.lean"),
                                       *(f"{a},{b}" for a, b in args)], text=True, timeout=30)
    lines = [*constants, "priv struct Room { cost: std.sync.Atomic<u64> }",
             "priv struct Acceptor { room: Room }", test_turn.boundary.function(room, "note_cost"),
             'test "dispatch estimate" {',
             "    let listener = Acceptor { room: Room { cost: std.sync.Atomic.new<u64>(30000) } }",
             "    note_cost(listener, 400000)", "    assert listener.room.cost.load(.Relaxed) == QUICK_NS",
             "    note_cost(listener, 50008)", "    assert listener.room.cost.load(.Relaxed) > QUICK_NS"]
    for (before, spent), value in zip(args, results.splitlines(), strict=True):
        lines += [f"    listener.room.cost.store({before}, .Relaxed)",
                  f"    note_cost(listener, {spent})", f"    assert listener.room.cost.load(.Relaxed) == {int(value)}"]
    return "\n".join([*lines, "}"])


class NativeCost(unittest.TestCase):
    def test_estimate(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for old, new in ((confirm_cost.NEW, confirm_cost.OLD), ("before < QUICK_NS", "before <= QUICK_NS"),
                         ("SLOWEST_NS: u64 = 400000", "SLOWEST_NS: u64 = 500000")):
            with self.subTest(old=old):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertRegex(log, r"(?:assertion_failed|assert failed) in wire:dispatch estimate")
