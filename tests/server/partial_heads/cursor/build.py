"""Build both measured examples and instrumented copies in isolated trees."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...slow_replies.dispatch.build import ROOT, edit
from .timing import COMPACT, PINS, SHORT, parse, digest


def enable_output(wire):
    for name in ("listener.blood", "shutdown.blood"):
        path = wire / name
        for line in path.read_text().splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn abandon<",
                                "priv fn end_upload<", "priv fn visit_guest<")):
                edit(path, (line, line.replace("needs { ", "needs { std.sys.Stdio, ")))


def instrument(wire, variant, pins=PINS):
    old = variant == "copy" or pins == SHORT
    if variant == "forget":
        edit(wire / "shutdown.blood", ("line_start: guest.line_start,", "line_start: 0,"))
    enable_output(wire)
    edit(wire / "room.blood", ("priv linear struct Visit {", """priv linear struct Visit {
    prefix: u64 = 0,
    prior_start: u64 = 0,
    inspected: u64 = 0,
    changes: u64 = 0,
    skipped: u64 = 0,"""))
    idle = wire / "idle.blood"
    # Instrument a copy of the exact loop used by the head. The trailer
    # path retains its own uninstrumented call.
    source = idle.read_text()
    name = "lengthens" if old else "line_after"
    begin = source.index("priv fn " + name + "(")
    helper = source[begin:source.index("\n}", begin)+2]
    measured = helper.replace(name + "(", "measured(mut visit: Visit, ")
    if old:
        measured = measured.replace("while start > 0 && bytes[start-1] != 10 { start -= 1 }", """while start > 0 {
        visit.inspected += 1
        if bytes[start-1] == 10 { break }
        start -= 1
    }
    visit.prior_start = start""")
        edit(idle, ("if !lengthens(rx.view_of(), judged) && decided(peer, rx, policy, false) { return .Request }",
                    """if measured(mut visit, rx.view_of(), judged) { visit.skipped = 1 }
            else if decided(peer, rx, policy, false) { return .Request }"""))
    else:
        measured = measured.replace("while i > from {", "while i > from {\n        visit.inspected += 1")
        edit(idle, ("            if !lengthens(rx.view_of(), judged, start) {", """            visit.prior_start = start
            if !lengthens(rx.view_of(), judged, start) {"""),
             ("                start = line_after(rx.view_of(), judged, start)\n            }",
              "                start = measured(mut visit, rx.view_of(), judged, start)\n            } else { visit.skipped = 1 }"))
    edit(idle, (helper, helper + "\n\n" + measured),
         ("    let judged = seen", """    visit.changes = 0
    let judged = seen"""),
         ("            if whole_head(rx.view_of(), judged)", """            visit.prefix = judged
            visit.inspected = 0
            visit.skipped = 0
            visit.changes += 1
            if whole_head(rx.view_of(), judged)"""))
    cursor = "0" if old else "visit.line_start.to_u64()" if pins == COMPACT else "visit.line_start"
    edit(wire / "shutdown.blood",
         ("    guest.used = visit.used", r"""    if visit.parked && visit.head.len() != 0 && visit.changes != 0 {
        let prior = visit.prefix
        let before = visit.prior_start
        let length = visit.head.len()
        let start: u64 = """ + cursor + r"""
        let count = visit.inspected
        let changes = visit.changes
        let skipped = visit.skipped
        let guest_bytes = std.mem.size_of<Guest>()
        let seat_bytes = std.mem.size_of<Option<Guest>>()
        std.sys.Stdio.write_err_bytes("$prior $before $length $start $count $changes $skipped $guest_bytes $seat_bytes\n") ?? ()
        std.sys.Stdio.write_err_bytes(visit.head.view_of()) ?? ()
    }
    guest.used = visit.used"""))


def build(out, variant, trace, pins=PINS):
    pin = pins["copy" if variant == "copy" else "cursor"]
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        source = subprocess.check_output(["git", "archive", pin, "*.blood"], cwd=ROOT)
        subprocess.run(["tar", "-xC", tree], input=source, check=True)
        if trace:
            instrument(tree / "src/blood", variant, pins)
        example = tree / "examples/blood"
        for command in (["check"], ["lint"], ["build", "-o", "hello"]):
            subprocess.run(["blood", *command], cwd=example, check=True)
        shutil.copy(example / "hello", out)
    print(pin, variant, trace, digest(out), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parse(parser)
    directory = args.root / ("checked" if args.trace else "plain")
    directory.mkdir(parents=True, exist_ok=True)
    variants = ("copy", "cursor", "forget") if args.trace and args.pins != SHORT else ("copy", "cursor")
    for variant in variants:
        build(directory / variant, variant, args.trace, args.pins)
