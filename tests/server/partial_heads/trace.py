"""Observe one worker visit at a time in a separate diagnostic build."""
from ..slow_replies.dispatch.build import edit
from .build import COPY


def instrument(wire, policy, size=False):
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
        space = " " * (12 if policy in ("bounded", "rounded") else 8)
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
    if size:
        reads(wire, policy)


def reads(wire, policy):
    # Reset on entry to await_head. A pipelined head can start with
    # bytes left by an earlier request in the same worker visit.
    edit(wire / "room.blood",
         ("    source_cap: u64 = 0,", """    source_cap: u64 = 0,
    reads: u64 = 0,
    offered: u64 = 0,
    first_len: u64 = 0,
    first_cap: u64 = 0,
    first_ask: u64 = 0,
    last_cap: u64 = 0,
    last_ask: u64 = 0,"""))
    call = "arrived(peer, mut rx)" if policy == "copy" else "arrived_upto(peer, mut rx, ask)"
    marker = f"        match ({call}?) {{\n            // The parser"
    amount = "IO_BLOCK_BYTES" if policy == "copy" else "ask"
    edit(wire / "idle.blood",
         ("    let judged = seen", """    visit.reads = 0
    visit.offered = 0
    let judged = seen"""),
         (marker, """        let amount = """ + amount + """
        if visit.reads == 0 {
            visit.first_len = rx.len()
            visit.first_cap = rx.cap()
            visit.first_ask = amount
        }
        visit.reads += 1
        visit.offered += amount
        visit.last_cap = rx.cap()
        visit.last_ask = amount
""" + marker))
    edit(wire / "shutdown.blood",
         ("        let after = visit.until", """        let after = visit.until
        let reads = visit.reads
        let offered = visit.offered
        let initial = visit.first_len
        let room = visit.first_cap
        let first = visit.first_ask
        let last_cap = visit.last_cap
        let last = visit.last_ask"""),
         (r'$before $after\n', r'$before $after $reads $offered $initial $room $first $last_cap $last\n'))
