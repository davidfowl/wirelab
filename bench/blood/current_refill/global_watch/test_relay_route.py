"""Check the compiler inputs against the proved routes and recorded visits."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import relay_route as route, route_marks, test_relay, test_storage

HERE = Path(__file__).parent


def validate(src, edges):
    if src.count("std.sync.Channel.new<RelayHint>(1)") != 4:
        raise ValueError("depth")
    helper = src.split("priv fn helper<")[1].split("priv fn section(")[0]
    if helper.count("try inbox.recv()") != 1 or "hints.recv()" in helper:
        raise ValueError("receiver")
    if helper.count("help_here(hint, hints,") != 4:
        raise ValueError("forward")
    for i, other in edges:
        expected = f"helper(a, b, c, d, options, app, control, budget.free, box{i}, box{other})"
        donor = f"donor({'abcd'[i]}, options, app, control, budget.free, {i}, box{i})"
        if src.count(expected) != 1 or src.count(donor) != 1:
            raise ValueError("route")
        if src.count(f"Channel.close(box{i})") != 1 or src.count(f"Channel.close_drain(move box{i})") != 1:
            raise ValueError("cleanup")


class TestRoute(unittest.TestCase):
    def test_topology(self):
        rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"RelayRoute.lean"],
                                       text=True).splitlines()
        edges = [tuple(map(int, line.split())) for line in rows]
        self.assertEqual(len(edges), 4)
        src = route.route(test_relay.source())
        validate(src, edges)
        for old, new, reason in (("box3, box0)", "box3, box3)", "route"),
                                 ("box3, box0)", "box3, box1)", "route"),
                                 ("try inbox.recv()", "try hints.recv()", "receiver"),
                                 ("Channel.close(box2)", "Channel.close(box3)", "cleanup"),
                                 ("new<RelayHint>(1)", "new<RelayHint>(2)", "depth")):
            with self.assertRaisesRegex(ValueError, reason):
                validate(src.replace(old, new), edges)

    def test_closed_or_full(self):
        # The recipient is unavailable. A full and then a closed inbox
        # must both leave the guest owned and served by the original helper.
        fixture = test_relay.fixture(route.route(test_relay.source()))
        prefix, _ = fixture.split('test "relay"')
        program = prefix + """
test "refusal" {
    let pending = Vec.new_linear<Guest>()
    for i in 0..17 { pending.push_linear(Guest { tag: i }) }
    let watch = Watch { due: move pending }
    let listener = Acceptor { room: Room { aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)) } }
    let hints = std.sync.Channel.new<RelayHint>(1)
    let seen: Vec<u64> = []
    offer_relay(hints, 1, 1)
    help_here(RelayHint { part: 3, budget: 4 }, hints, listener, mut seen)
    assert seen.len() == 8
    assert receive(hints).part == 1
    std.sync.Channel.close(hints)
    help_here(RelayHint { part: 3, budget: 3 }, hints, listener, mut seen)
    assert seen.len() == 16
    for i in 0..16 { assert seen[i] == 16 - i }
    let Acceptor { room } = move listener
    let Room { aside } = move room
    let old = std.sync.Mutex.into_inner(move aside)
    if move old is .Some(other) { drop_watch(move other) }
    std.sync.Channel.close_drain(move hints) { move _item => () }
}
"""
        status, log = test_storage.native(program)
        self.assertEqual(status, 0, log)

    def test_endpoints(self):
        row = json.loads((HERE/"route-marks.json").read_text())
        # The recorded burst exposed no successor visit. Retain that miss.
        with redirect_stdout(StringIO()):
            self.assertEqual(route_marks.replay(row), 1)
        direct = row["marks"][0].split()
        self.assertEqual(direct[0], "4")
        wrong = direct.copy()
        wrong[1] = str((int(direct[1]) + 1) % 4)
        with self.assertRaisesRegex(ValueError, "donor route"):
            route_marks.replay(dict(row, marks=[" ".join(wrong)]))
        # Synthetic marks exercise a valid and invalid destination for
        # each sender. These do not count as observed helper work.
        for sender in range(4):
            child = direct.copy()
            child[:2] = [str(sender), str((sender + 1) % 4)]
            child[4:6] = ["4", "3"]
            with redirect_stdout(StringIO()):
                self.assertEqual(route_marks.replay(dict(row, marks=[" ".join(child)])), 0)
            child[1] = str(sender)
            with self.assertRaisesRegex(ValueError, "successor route"):
                route_marks.replay(dict(row, marks=[" ".join(child)]))

    def test_independent_visit(self):
        row = json.loads((HERE/"route-marks-review.json").read_text())
        direct = [line for line in row["marks"] if line.startswith("4 ")]
        with redirect_stdout(StringIO()) as log:
            self.assertEqual(route_marks.replay(row), 0)
            self.assertIn("successor visits by edge [((1, 2), 8)]", log.getvalue())
            self.assertIn("visits 24 from successor hints 8 peak 1", log.getvalue())
            self.assertEqual(route_marks.replay(dict(row, marks=direct)), 1)

    def test_visit_chain(self):
        # Exercise each directed edge with the generated store's loop.
        # Four sequential turns replace thread scheduling in this fixture.
        src = route.route(test_relay.source())
        prefix = test_relay.fixture(src).split('test "relay"')[0]
        body = """
test "four hops" {
    let pending = Vec.new_linear<Guest>()
    for i in 0..32 { pending.push_linear(Guest { tag: i }) }
    let watch = Watch { due: move pending }
    let listener = Acceptor { room: Room { aside: std.sync.Mutex.new<Option<Watch>>(.Some(move watch)) } }
    let seen: Vec<u64> = []
"""
        for i in range(4):
            body += f"    let box{i} = std.sync.Channel.new<RelayHint>(1)\n"
        body += "    offer_relay(box3, 3, 4)\n"
        for turn, worker in enumerate((3, 0, 1, 2)):
            line, = (line for line in src.splitlines()
                     if f"let {'pqrs'[worker]} = fork {{ helper(" in line)
            inbox, outbox = line.split("budget.free, ")[1].split(")")[0].split(", ")
            body += f"""    let msg{turn} = receive({inbox})
    assert msg{turn}.part == 3 && msg{turn}.budget == {4-turn}
    help_here(msg{turn}, {outbox}, listener, mut seen)
    assert seen.len() == {8*(turn+1)}
"""
        for i in range(4):
            body += f"""    assert (box{i}.try_recv()) is .Err(_)
    std.sync.Channel.close_drain(move box{i}) {{ move _item => () }}
"""
        body += """
    for i in 0..32 { assert seen[i] == 31 - i }
    let Acceptor { room } = move listener
    let Room { aside } = move room
    let old = std.sync.Mutex.into_inner(move aside)
    if move old is .Some(other) { drop_watch(move other) }
}
"""
        status, log = test_storage.native(prefix + body)
        self.assertEqual(status, 0, log)
        for wrong in ("box1", "box3"):
            broken = route.change(body, "help_here(msg0, box0,", f"help_here(msg0, {wrong},")
            status, log = test_storage.native(prefix + broken)
            self.assertEqual(status, 1, log)
            self.assertIn("assertion_failed in wire:receive", log)
