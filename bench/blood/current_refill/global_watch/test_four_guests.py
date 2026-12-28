"""Exercise generated Blood handoffs using numbered linear guests and real channels."""
from pathlib import Path
import subprocess
import unittest

from . import four_guests, test_fanout, test_storage, test_turn
from ..switch_build import change

HERE = Path(__file__).parent

TYPES = """
priv linear struct Guest { place: u64 }
priv linear struct Watch { due: Vec<Guest> }

priv fn drop_guest(move guest: Guest) {
    let Guest { .. } = move guest
}

priv fn number(move guest: Guest) -> u64 {
    let Guest { place } = move guest
    place
}
"""

CHECK = """
priv fn check_box(move box: std.sync.Channel<Transfer>, expected: u64) -> bool needs { std.sys.Net } {
    let next = box.try_recv()
    let good = match move next {
        .Ok(item) => {
            let Transfer { tag, first, second, third, fourth } = move item
            let a = number(move first)
            let b = number(move second)
            let c = number(move third)
            let d = number(move fourth)
            tag == 3 && expected != 0 && a == expected && b + 1 == a && c + 2 == a && d + 3 == a
        },
        .Err(_) => expected == 0,
    }
    std.sync.Channel.close_drain(move box) { move item => discard_transfer(move item) }
    good
}

priv fn probe(ready: u64, count: u64, left: u64, a: u64, b: u64, c: u64, d: u64, closed: bool) -> bool needs { std.sys.Net } {
    let state = Watch { due: Vec.new_linear<Guest>() }
    for place in 1..ready { state.due.push_linear(Guest { place }) }
"""


def program():
    fn = test_turn.boundary.function
    src = four_guests.workers(test_fanout.source())
    packet, = (line for line in src.splitlines() if line.startswith("priv linear struct Transfer"))
    lines = [TYPES, packet, fn(test_storage.original("room"), "pop_due")]
    lines += [fn(src, name) for name in ("take_four", "restore_guest", "discard_transfer", "offers", "fan")]
    lines.append(CHECK)
    for i, seat in enumerate("abcd"):
        lines.append(f"""    let box{i} = std.sync.Channel.new<Transfer>(1)
    if {seat} == 128 {{
        if closed {{ std.sync.Channel.close(box{i}) }}
        else {{
            let job = Transfer {{ tag: 3, first: Guest {{ place: 128 }}, second: Guest {{ place: 127 }},
                third: Guest {{ place: 126 }}, fourth: Guest {{ place: 125 }} }}
            match move box{i}.try_send(move job) {{
                .Ok(_) => {{}},
                .Err(.Full {{ item }}) => discard_transfer(move item),
                .Err(.Closed {{ item }}) => discard_transfer(move item),
            }}
        }}
    }}""")
    lines.append(f"    fan(mut state, {test_fanout.channels(src, 3)}, 3, count)")
    for i, seat in enumerate("abcd"):
        lines.append(f"    let good{i} = check_box(move box{i}, if closed && {seat} == 128 {{ 0 }} else {{ {seat} }})")
    lines.append("""    let good = state.due.len() == left
    for n in 0..state.due.len() { if state.due[n].place != n + 1 { good = false } }
    let Watch { due } = move state
    due.drain_with { move guest => drop_guest(move guest) }
    good && good0 && good1 && good2 && good3
}
test "four packets" {
    provide { std.sys.Host } {""")
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"FourGuests.lean"],
                                   text=True).splitlines()
    if len(rows) != 128:
        raise ValueError("vectors")
    for row in rows:
        ready, count, left = map(int, row.split())
        seats = [ready - 1 - 4*i if i < count else 0 for i in range(4)]
        a, b, c, d = seats
        lines.append(f"        assert offers({ready}) == {count}")
        lines.append(f"        assert probe({ready}, offers({ready}), {left}, {b}, {c}, {d}, {a}, false)")
    for mask in range(16):
        seats, left = [], 31
        for i in range(4):
            accepted = mask & (1 << i)
            seats.append(left if accepted else 128)
            if accepted:
                left -= 4
        a, b, c, d = seats
        for closed in ("false", "true"):
            lines.append(f"        assert probe(32, 4, {left}, {b}, {c}, {d}, {a}, {closed})")
    for n in range(4):
        lines.append(f"        assert probe({n+1}, 1, {n}, 0, 0, 0, 0, false)")
    return "\n".join(lines + ["    }", "}"])


class Four(unittest.TestCase):
    def test_native(self):
        code = program()
        status, log = test_storage.native(code)
        self.assertEqual(status, 0, log)
        for width in (3, 4):
            names = four_guests.NAMES[:width]
            old = four_guests.restore(names)
            if width == 3:
                old = "\n".join("    " + line for line in old.splitlines())
            new = old.replace("move first", "move TEMP").replace("move second", "move first").replace("TEMP", "second")
            with self.subTest(width=width):
                status, log = test_storage.native(change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertIn("assert failed in wire:four packets", log)
