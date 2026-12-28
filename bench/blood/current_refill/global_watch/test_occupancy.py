"""Compare constant-size answers with the native slot scan at every transition."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import natural_vacancy as nv, occupancy, test_natural_vacancy as original, test_storage, test_turn
from ..switch_build import change


def source():
    return occupancy.count(occupancy.guard_park.park(occupancy.prefix_mirror.skip(nv.recheck(original.source()))))


CASES = """
priv fn check_counts(parts: u64, size: u64) {
    let group = directory(size, parts)
    defer close_directory(move group)
    let width = size / parts
    group.with { dir =>
        assert !packed(dir)
        for i in 0..size {
            bump(dir, i / width)
            publish_in(dir, i / width, width, i % width, NEVER)
            assert packed(dir) == choose(dir, 0, 0).full
        }
        assert packed(dir)
        for i in 0..size {
            let part = i / width
            let pos = i % width
            publish_in(dir, part, width, pos, 10)
            assert packed(dir)
            publish_in(dir, part, width, pos, 0)
            assert !packed(dir) && !choose(dir, 0, 0).full
            bump(dir, part)
            publish_in(dir, part, width, pos, NEVER)
            assert packed(dir) && choose(dir, 0, 0).full
        }
    }
}

test "count vacancies" {
    check_counts(1, 8)
    check_counts(2, 8)
    check_counts(4, 8)
    check_counts(4, 1024)
}
"""


def code(src):
    with patch.object(test_turn, "CASES", ""):
        directory = test_turn.extract(src[src.index("// Slots are 0"):])
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                    Path(__file__).with_name("Occupancy.lean")], text=True).splitlines()
    assert len(rows) == 36
    tests = []
    for row in rows:
        rest, old, new, expected = row.split()
        tests.append(f"""    verify({rest}, {old}, {new}, {expected})""")
    return directory + "\n" + test_turn.boundary.function(src, "bump") + CASES + """
priv fn verify(rest: u64, old: u64, next: u64, expected: u64) {
    let room = published(rest + 1)
    publish(mut room, 0, old)
    publish(mut room, 0, next)
    assert room.vacant == expected && room.seats[0] == next
}
test "counter transitions" {
""" + "\n".join(tests) + "\n}\n"


class Occupancy(unittest.TestCase):
    def test_native(self):
        src = source()
        self.assertIn("turn.reserved || !packed(dir)", src)
        self.assertIn("group.with { dir => packed(dir) }", src)
        self.assertIn("let pick = choose(dir, now, patience(", src)
        good = code(src)
        status, log = test_storage.native(good)
        self.assertEqual(status, 0, log)
        for broken in (change(good, "old != 0 && stamp == 0", "old != 0 && stamp == 1"),
                       change(good, "d.vacant == 0", "d.vacant <= 1")):
            status, log = test_storage.native(broken)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_counts", log)

    def test_rival(self):
        # Publish the zero using the production write, before the history bump.
        program = original.program(source())
        program = change(program, "slots => slots[0] = 0", "slots => publish(mut slots, 0, 0)")
        program = change(program, "slots => slots[0]", "slots => slots.seats[0]")
        status, log = test_storage.native(program)
        self.assertEqual(status, 0, log)

    def test_snapshot(self):
        from . import model
        model.check("safe", module="Occupancy")
        model.check("unlock", "answer = TRUE", "everFull = FALSE", module="Occupancy")
        model.check("skip", "answer = TRUE", "everFull = FALSE", module="Occupancy")
