"""Observe one worker visit at a time in a separate diagnostic build."""
from ..slow_replies.dispatch.build import edit
from .build import COPY


def instrument(wire, policy):
    # Keep diagnostics outside the measured interval. A trace line means
    # that a worker is about to give up a nonempty, incomplete head.
    for file in ("listener.blood", "shutdown.blood"):
        path = wire / file
        for line in path.read_text().splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn abandon<",
                                "priv fn end_upload<", "priv fn visit_guest<")):
                edit(path, (line, line.replace("needs { ", "needs { std.sys.Stdio, ")))
    edit(wire / "room.blood",
         ("priv struct Visit {", """priv struct Visit {
    source_cap: u64 = 0,
    copied: u64 = 0,"""))
    idle = wire / "idle.blood"
    if policy != "move":
        space = " " * (12 if policy == "bounded" else 8)
        line = space + COPY.strip()
        edit(idle, (line + "\n", line + "\n" + space + "visit.copied = visit.head.len()\n"))
    marker = "    }\n    if rx.len() != 0 {\n"
    edit(idle, (marker, marker + "        visit.source_cap = rx.cap()\n"))
    edit(wire / "shutdown.blood",
         ("    let visit = Visit { used: guest.used,", """    let previous = guest.head.len()
    let before = guest.until
    let bytes = std.perf.heap_bytes()
    let allocations = std.perf.heap_allocs()
    let copies = std.perf.buffer_copies()
    let visit = Visit { used: guest.used,"""),
         ("    guest.used = visit.used", r"""    if visit.source_cap != 0 {
        let allocated = std.perf.heap_bytes() - bytes
        let calls = std.perf.heap_allocs() - allocations
        let operations = std.perf.buffer_copies() - copies
        let length = visit.head.len()
        let cap = visit.head.cap()
        let source = visit.source_cap
        let count = visit.copied
        let after = visit.until
        std.sys.Stdio.write_err_bytes("$previous $length $source $cap $count $allocated $calls $operations $before $after\n") ?? ()
        std.sys.Stdio.write_err_bytes(visit.head.view_of()) ?? ()
    }
    guest.used = visit.used"""))
