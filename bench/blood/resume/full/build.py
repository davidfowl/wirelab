"""Compare a full-buffer probe with the exact §648 receive policy."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from ..lazy import build as lazy
from ..lazy.build import edit

ARMS = ("prior", "probe")
CALL = "        match (arrived_upto(peer, mut rx, ask)?) {"
PROBE = """        let next = if spare == 0 && rx.len() >= 4096 {
            let extra = std.bytes.Bytes.new()
            let state = arrived_upto(peer, mut extra, 1)?
            if extra.len() != 0 { rx.push_bytes(extra.view_of()) }
            state
        } else { arrived_upto(peer, mut rx, ask)? }
        match next {"""


def prepare(tree, arm, trace):
    example = lazy.prepare(tree, "lazy", trace)
    wire = tree / "src/blood"
    idle = wire / "idle.blood"
    call = PROBE if arm == "probe" else CALL
    if trace:
        edit(wire/"room.blood", ("    copied: u64 = 0,", """    copied: u64 = 0,
    reads: u64 = 0,
    probes: u64 = 0,
    extras: u64 = 0,
    old_len: u64 = 0,
    last_room: u64 = 0,
    recv_heap: u64 = 0,
    recv_calls: u64 = 0,
    last_heap: u64 = 0,
    last_calls: u64 = 0,"""))
        edit(idle, ("    visit.changes = 0", """    visit.changes = 0
    visit.old_len = seen
    visit.reads = 0
    visit.probes = 0
    visit.extras = 0
    visit.recv_heap = 0
    visit.recv_calls = 0"""))
        if arm == "probe":
            call = call.replace("let extra =", "visit.probes += 1\n            let extra =")
            call = call.replace("rx.push_bytes", "visit.extras += 1\n                rx.push_bytes")
        else:
            call = "        let next = arrived_upto(peer, mut rx, ask)?\n        match next {"
        call = """        visit.reads += 1
        visit.last_room = rx.cap()
        let heap = std.perf.heap_bytes()
        let allocs = std.perf.heap_allocs()
""" + call.replace("        match next {", """        visit.last_heap = std.perf.heap_bytes() - heap
        visit.last_calls = std.perf.heap_allocs() - allocs
        visit.recv_heap += visit.last_heap
        visit.recv_calls += visit.last_calls
        match next {""")
        edit(wire/"shutdown.blood",
             ("        let copied = visit.copied", """        let initial = visit.old_len
        let reads = visit.reads
        let probes = visit.probes
        let extras = visit.extras
        let room = visit.last_room
        let heap = visit.recv_heap
        let allocs = visit.recv_calls
        let last = visit.last_heap
        let calls = visit.last_calls
        let copied = visit.copied"""),
             ("$copied $cap", "$copied $cap $initial $reads $probes $extras $room $heap $allocs $last $calls"))
    edit(idle, (CALL, call))
    return example


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--plain", action="store_true")
    args = parser.parse_args()
    lazy.check_source()
    with patch.object(lazy.reference, "prepare", prepare):
        for arm in (("probe",) if args.plain else ARMS):
            lazy.reference.build(args.root.resolve(), arm, not args.plain)
