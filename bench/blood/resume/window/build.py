"""Compare two full-head receive paths on the same Blood sources."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from ..full import build as full
from ..lazy.build import edit


def prepare(tree, arm, trace):
    if arm not in ("probe", "window"):
        raise ValueError(arm)
    example = full.prepare(tree, "probe", trace)
    if arm == "probe":
        return example

    wire = tree / "src/blood"
    # Keep the window on the serving stack. Neither Guest nor the slot
    # table holds a reference when a worker parks a connection.
    edit(wire / "room.blood", ("priv linear struct Visit {", """priv linear struct Visit {
    window: std.bytes.Bytes = std.bytes.Bytes.new(),"""))
    stop = wire / "shutdown.blood"
    serve = "visit_guest(listener, options, app, control, budget, move guest)"
    receive = "visit_guest(listener, options, app, control, budget, move guest, mut window)"
    edit(stop,
         ("    if guest.upload is .Some(_) { " + serve + " }",
          "    let window = std.bytes.Bytes.new()\n    if guest.upload is .Some(_) { " + receive + " }"),
         ("    if index == 0 { start_watch(listener, options) }",
          "    if index == 0 { start_watch(listener, options) }\n    let window = std.bytes.Bytes.new()"),
         ("                " + serve, "                " + receive),
         ("move guest: Guest) needs { " + ("std.sys.Stdio, " if trace else "") +
          "std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } {\n    let began = std.sys.Clock.now()",
          "move guest: Guest, mut window: std.bytes.Bytes) needs { " + ("std.sys.Stdio, " if trace else "") +
          "std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } {\n    let began = std.sys.Clock.now()"),
         ("    let visit = Visit { used: first,", """    let visit = Visit {
        window: std.mem.replace<std.bytes.Bytes>(mut window, std.bytes.Bytes.new()),
        used: first,"""),
         ("    let Visit { .. } = move visit", """    window = std.mem.replace<std.bytes.Bytes>(mut visit.window, std.bytes.Bytes.new())
    let Visit { .. } = move visit"""))
    edit(wire / "idle.blood",
         ("let extra = std.bytes.Bytes.new()", "visit.window.clear()"),
         ("arrived_upto(peer, mut extra, 1)?", "arrived_upto(peer, mut visit.window, ask)?"),
         ("if extra.len() != 0", "if visit.window.len() != 0"),
         ("rx.push_bytes(extra.view_of())", "rx.push_bytes(visit.window.view_of())"))
    if trace:
        edit(stop, ("    let visit = Visit {", """    let old_window = window.cap()
    let visit = Visit {"""),
             ("        let copied = visit.copied", """        let new_window = visit.window.cap()
        let staged = if visit.extras == 0 { 0 } else { visit.window.len() }
        let copied = visit.copied"""),
             ("$last $calls", "$last $calls $old_window $new_window $staged"))
    return example


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("arm", choices=("window", "probe"))
    p.add_argument("--plain", action="store_true")
    args = p.parse_args()
    full.lazy.check_source()
    with patch.object(full.lazy.reference, "prepare", prepare):
        full.lazy.reference.build(args.root.resolve(), args.arm, not args.plain)
