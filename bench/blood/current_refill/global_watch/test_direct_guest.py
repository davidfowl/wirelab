"""Exercise the actual fan and restoration with numbered linear guests."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import direct_guest, direct_marks, test_fanout, test_storage, test_turn

HERE = Path(__file__).parent
TYPES = """
priv linear struct Guest { place: u64 }
priv linear struct Watch { due: Vec<Guest> }
priv linear struct Transfer { tag: u64, guest: Guest }

priv fn dispose(move item: Transfer) {
    let Transfer { guest, .. } = move item
    let Guest { .. } = move guest
}

priv fn check_box(move box: std.sync.Channel<Transfer>, expected: u64, closed: bool) -> bool {
    let next = box.try_recv()
    let good = match move next {
        .Ok(item) => {
            let Transfer { tag, guest } = move item
            let Guest { place } = move guest
            !closed && place == expected && tag == 3
        },
        .Err(_) => closed,
    }
    std.sync.Channel.close_drain(move box) { move item => dispose(move item) }
    good
}
"""


def program(src):
    fn = test_turn.boundary.function
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"DirectGuest.lean"],
                                   text=True).splitlines()
    if len(rows) != 16:
        raise ValueError("missing vectors")
    lines = [TYPES, fn(test_storage.original("room"), "pop_due"), fn(src, "restore_guest"),
             fn(src, "offers"), fn(src, "fan"),
             """priv fn probe(a: u64, b: u64, c: u64, d: u64, left: u64, closed: bool) -> bool {
    let state = Watch { due: Vec.new_linear<Guest>() }
    for place in 1..32 { state.due.push_linear(Guest { place }) }"""]
    for i, seat in enumerate("abcd"):
        lines.append(f"""    let box{i} = std.sync.Channel.new<Transfer>(1)
    if {seat} == 0 {{
        if closed {{ std.sync.Channel.close(box{i}) }}
        else {{
            let job = Transfer {{ tag: 3, guest: Guest {{ place: 0 }} }}
            match move box{i}.try_send(move job) {{
                .Ok(_) => {{}},
                .Err(.Full {{ item }}) => dispose(move item),
                .Err(.Closed {{ item }}) => dispose(move item),
            }}
        }}
    }}""")
    lines.append(f"    fan(mut state, {test_fanout.channels(src, 3)}, 3, offers(32))")
    for i, seat in enumerate("abcd"):
        lines.append(f"    let good{i} = check_box(move box{i}, {seat}, closed && {seat} == 0)")
    lines.append("""    let good = state.due.len() == left
    for n in 0..state.due.len() { if state.due[n].place != n + 1 { good = false } }
    let Watch { due } = move state
    due.drain_with { move guest => let Guest { .. } = move guest }
    good && good0 && good1 && good2 && good3
}
test "transfer" {""")
    for row in rows:
        a, b, c, d, left = map(int, row.split())
        for closed in ("false", "true"):
            lines.append(f"    assert probe({b}, {c}, {d}, {a}, {left}, {closed})")
    return "\n".join(lines + ["}"])


class Direct(unittest.TestCase):
    def test_native(self):
        src = direct_guest.workers(test_fanout.source())
        code = program(src)
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for reason in ("Full", "Closed"):
            case = f".Err(.{reason} {{ item }}) => {{ restore_guest(mut state, move item) }}"
            broken = code.replace(case, case.replace("restore_guest(mut state, ", "dispose("))
            self.assertEqual(code.count(case), 4)
            status, log = test_storage.native(broken)
            self.assertEqual(status, 1, log)
            self.assertIn("assert failed in wire:transfer", log)

    def test_wiring(self):
        for marked in (True, False):
            src = direct_guest.workers(test_fanout.source(marked), marked)
            self.assertEqual(src.count("Channel.new<Transfer>(1)"), 4)
            self.assertEqual(src.count("move item => discard_transfer(move item)"), 4)
            watch = test_turn.boundary.function(src, "with_hints")
            self.assertLess(watch.index("fan(mut state,"), watch.index("set_aside("))
            service = src.split("priv fn help_here<")[1].split("priv fn helper<")[0]
            self.assertLess(service.index("budget, move first)"), service.index("in 1..8"))
            self.assertLess(service.index("in 1..8"), service.index("borrow_ready("))

    def test_replay(self):
        row = json.loads((HERE/"direct-marks.json").read_text())
        with redirect_stdout(StringIO()) as log:
            self.assertEqual(direct_marks.replay(row), 1)
            self.assertIn("complete visits 4 peak for one publication 1", log.getvalue())
        review = json.loads((HERE/"direct-marks-review.json").read_text())
        with redirect_stdout(StringIO()) as log:
            self.assertEqual(direct_marks.replay(review), 1)
            self.assertIn("complete visits 8 peak for one publication 1", log.getvalue())
        marks = ["send 3 9 2 0 1 1 5", "send 3 9 2 1 2 1 4",
                 "direct 3 9 0 3 1 3 5 8", "direct 3 9 1 0 2 4 4 10"]

        def check(lines):
            with redirect_stdout(StringIO()):
                return direct_marks.replay(dict(row, window=[1, 11], marks=lines))

        self.assertEqual(check(marks[::-1]), 0)
        for bad in (marks[:-1], marks[:-1] + [marks[-1].replace("4 10", "3 10")]):
            with self.assertRaisesRegex(ValueError, "unmatched guest"):
                check(bad)
        with self.assertRaisesRegex(ValueError, "borrow attempt"):
            check(marks + ["visit 3 9 1 0 2 10 2 0 3 11"])
        with self.assertRaisesRegex(ValueError, "refused seat"):
            check(["send 0 1 2 0 1 0 3", "send 0 1 2 1 2 0 4"])
        with self.assertRaisesRegex(ValueError, "already transferred"):
            check(marks + ["send 3 9 3 2 3 0 4"])
        with self.assertRaisesRegex(ValueError, "attempt sequence"):
            check(marks + ["visit 3 9 0 3 1 9 2 2 3 10"])
        # Disjoint visits, but the worker cannot resume a prior packet.
        with self.assertRaisesRegex(ValueError, "interleaved packets"):
            check(["send 0 1 1 0 1 1 1", "send 0 2 1 0 2 1 2",
                   "direct 0 1 0 0 1 3 1 4", "direct 0 2 0 0 2 5 2 6",
                   "visit 0 1 0 0 1 7 1 1 3 8"])
