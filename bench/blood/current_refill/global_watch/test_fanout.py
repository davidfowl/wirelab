"""Run the emitted native donor with real inboxes and Lean routing vectors."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import fanout, fan_marks, floating, test_storage, test_turn
from ..switch_build import change

HERE = Path(__file__).parent


def source(marked=False):
    return fanout.workers(floating.workers(test_storage.original("shutdown")), marked)


def channels(src, part):
    line, = (line for line in src.splitlines() if f"donor({'abcd'[part]}," in line)
    return line.split(f"budget.free, {part}, ")[1].split(")")[0]


def program(src):
    fn = test_turn.boundary.function
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Fanout.lean"],
                                   text=True).splitlines()
    if len(rows) != 40:
        raise ValueError("missing vectors")
    lines = [fn(src, "offers"), fn(src, "fan"), 'test "fan_cases" {']
    for i in range(4):
        lines.append(f"    let box{i} = std.sync.Channel.new<u64>(1)")
    for row in rows:
        room, ready, count, *targets = map(int, row.split())
        lines.append(f"    assert offers({ready}) == {count}")
        lines.append(f"    fan({channels(src, room)}, {room}, offers({ready}))")
        for i in range(4):
            expected = f".Ok({room})" if i in targets else ".Err(_)"
            lines.append(f"    assert (box{i}.try_recv()) is {expected}")
    # Wrap from three to zero (already occupied), one (closed), then two.
    lines.extend(["    let _ = box0.try_send(0)", "    std.sync.Channel.close(box1)",
                  f"    fan({channels(src, 3)}, 3, 4)",
                  "    assert (box0.try_recv()) is .Ok(0)",
                  "    assert (box1.try_recv()) is .Err(_)",
                  "    assert (box2.try_recv()) is .Ok(3)",
                  "    assert (box3.try_recv()) is .Ok(3)"])
    for i in range(4):
        lines.append(f"    std.sync.Channel.close_drain(move box{i}) {{ move _item => () }}")
    return "\n".join(lines + ["}"])


class Fanout(unittest.TestCase):
    def test_native(self):
        src = source()
        status, log = test_storage.native(program(src))
        self.assertEqual(status, 0, log)
        for old, new in (("budget.free, 3, box3, box0, box1, box2", "budget.free, 3, box3, box0, box1, box0"),
                         ("let _ = h1.try_send(part)", "if (h1.try_send(part)) is .Err(_) { return }"),
                         ("ready / 8", "ready / 7")):
            status, log = test_storage.native(program(change(src, old, new)))
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:fan_cases", log)

    def test_wiring(self):
        for marked in (False, True):
            src = source(marked)
            kind = "Packet" if marked else "u64"
            self.assertEqual(src.count(f"Channel.new<{kind}>(1)"), 4)
            for i, task in enumerate("pqrs"):
                line, = [line for line in src.splitlines() if f"let {task} = fork {{ helper(" in line]
                self.assertIn(f"budget.free, box{i})", line)
                self.assertEqual(channels(src, i), ", ".join(f"box{(i+j)%4}" for j in range(4)))
            watch = test_turn.boundary.function(src, "with_hints")
            self.assertLess(watch.index("set_aside("), watch.index("fan("))
            self.assertEqual(watch.count("fan("), 1)
            self.assertNotIn("try_send", src.split("priv fn help_here<")[1].split("priv fn section(")[0])

    def test_witness(self):
        for name in ("fan-marks.json", "fan-marks-review.json"):
            row = json.loads((HERE/name).read_text())
            with redirect_stdout(StringIO()) as log:
                self.assertEqual(fan_marks.replay(row), 1)
                self.assertIn("offers 16 accepted 4 unobserved 0", log.getvalue())
                self.assertIn("('absent', 4)", log.getvalue())
        # Synthetic only. Two visits on different seats of one publication.
        marks = ["send 3 9 2 0 1 1", "send 3 9 2 1 2 1",
                 "visit 3 9 0 3 1 3 14 0 0 8", "visit 3 9 1 0 2 4 13 0 1 10"]

        def check(lines):
            with redirect_stdout(StringIO()):
                return fan_marks.replay(dict(row, window=[1, 11], marks=lines))

        self.assertEqual(check(marks[::-1]), 0)
        self.assertEqual(check(marks[:-1]), 1)
        reordered = ["send 3 9 2 0 2 1", "send 3 9 2 1 1 1",
                     "visit 3 9 0 3 2 3 14 0 0 8", "visit 3 9 1 0 1 4 13 0 1 10"]
        with self.assertRaisesRegex(ValueError, "donor send order"):
            check(reordered)
        for i, old, new, error in ((3, "1 0 2", "1 3 2", "route"),
                                   (3, "1 10", "0 10", "overlap"),
                                   (0, "1 1", "1 0", "refused"),
                                   (0, "2 0", "1 0", "incomplete offer")):
            broken = marks.copy()
            broken[i] = broken[i].replace(old, new)
            with self.assertRaisesRegex(ValueError, error):
                check(broken)
