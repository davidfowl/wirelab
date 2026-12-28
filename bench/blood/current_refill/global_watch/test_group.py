"""Check the actual quick loop indices, separately from socket races."""
import subprocess
import unittest
from unittest.mock import patch

from . import batch, build, model, test_turn


class Groups(unittest.TestCase):
    def test_interleaving(self):
        model.check("batch", module="Group")
        model.check("extend", "held = 17", module="Group")
        model.check("forget", "delivered = 0", module="Group")

    def test_indices(self):
        source = subprocess.check_output(["git", "show", build.spacing.BASE + ":src/blood/room.blood"],
                                         cwd=build.spacing.ROOT, text=True)
        modified = batch.batch(source)
        # Keep the exact boundaries and event index arithmetic. Replace
        # the network operation with a counter and the lock with the
        # extracted directory gate. The original slow loop is unchanged.
        _, fast = modified.split("    if most == NEVER {\n        let start: u64 = 0")
        work, slow = fast.split("        state.events.clear()\n        return clients\n    }\n")
        self.assertTrue(source.endswith(slow))
        loop, _ = work.split("                    let event = state.events[i]")
        loop = build.change(loop, "listener.room.table.with { table =>", "dir.gate.with { _ =>")
        cases = """
priv fn indices(dir: view Directory, count: u64) {
    let seen: u64 = 0
    let start: u64 = 0""" + loop + """
                    assert i + seen + 1 == count
                    seen += 1
                }
            }
            assert end > start && end - start <= 16
            start = end
        }
    assert seen == count
}

test "reverse scan" {
    let group = directory(1, 1)
    defer close_directory(move group)
    group.with { dir =>
        for size in 0..35 { indices(dir, size) }
        indices(dir, 1024)
    }
}
"""
        directory = (test_turn.HERE / "directory.blood.in").read_text()
        for before, after in ((None, None), ("count - 1 - n", "n"), ("start + 16", "start + 17")):
            with self.subTest(mistake=after):
                variant = cases if before is None else build.change(cases, before, after)
                with patch.object(test_turn, "CASES", variant):
                    status, log = test_turn.run(directory)
                if before is None:
                    self.assertEqual(status, 0, log)
                else:
                    self.assertEqual(status, 1, log)
                    self.assertIn("assertion_failed in wire:indices", log)
