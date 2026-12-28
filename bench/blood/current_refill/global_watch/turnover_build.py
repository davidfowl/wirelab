"""Carry the last departure in each seat to the next occupant's first reply."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from ..switch_build import change
from . import build, marks, service_build


def history(src):
    src = change(src, "priv linear struct Guest {", """priv linear struct Guest {
    watch_id: u64 = 0,
    previous: u64 = 0,
    prior_shutdown: u64 = 0,
    freed: u64 = 0,
    took: u64 = 0,
    entered: u64 = 0,
    accepted_at: u64 = 0,
    shutdown_at: u64 = 0,""")
    src = change(src, "priv struct Table {", """priv struct Table {
    previous: Vec<u64>,
    shutdown_at: Vec<u64>,
    freed: Vec<u64>,""")
    src = change(src, "let table = Table { seats:", """let table = Table {
        previous: Vec.filled<u64>(count, 0),
        shutdown_at: Vec.filled<u64>(count, 0),
        freed: Vec.filled<u64>(count, 0),
        seats:""")
    signature, = (line for line in src.splitlines() if line.startswith("priv fn begin_close("))
    src = change(src, signature, change(signature, "needs { std.sys.Net }", "needs { std.sys.Net, std.sys.Clock }"))
    src = change(src, "    guest.closing = true", """    guest.shutdown_at = std.sys.Clock.now()
    guest.closing = true""")
    src = change(src, "    drop_guest(move guest)\n    table.vacant.push(place)",
                 """    table.previous[place] = guest.began
    table.shutdown_at[place] = guest.shutdown_at
    drop_guest(move guest)
    table.vacant.push(place)""")
    src = change(src, "    publish_slot(table, place, 0)\n    leave_place(listener, place)",
                 """    publish_slot(table, place, 0)
    leave_place(listener, place)
    table.freed[place] = std.sys.Clock.now()""")
    src = change(src, "        let accepted = listener.socket.with { current => try accept_one(current) }",
                 """        let took = std.sys.Clock.now()
        let (entered, accepted) = listener.socket.with { current =>
            let stamp = std.sys.Clock.now()
            (stamp, try accept_one(current))
        }
        let accepted_at = std.sys.Clock.now()""")
    return change(src, "            filled_slot(table)", """            guest.previous = table.previous[place]
            guest.prior_shutdown = table.shutdown_at[place]
            guest.freed = table.freed[place]
            guest.watch_id = table.part
            guest.took = took
            guest.entered = entered
            guest.accepted_at = accepted_at
            filled_slot(table)""")


def observe(root, src):
    src = service_build.observe(root, src)
    path = root / "src/blood/shutdown.blood"
    workers = change(path.read_text(), "    if visit.requests != 0 {",
                     "    if visit.requests != 0 && (visit.sequence == 0 || visit.sequence == 40) {")
    path.write_text(change(workers, '        std.sys.Stdio.write_out("$accepted $place',
                           '''        let part = guest.watch_id
        let previous = guest.previous
        let shutdown = guest.prior_shutdown
        let freed = guest.freed
        let took = guest.took
        let entered = guest.entered
        let got = guest.accepted_at
        std.sys.Stdio.write_out("$part $previous $shutdown $freed $took $entered $got $accepted $place'''))
    return history(src)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with patch.object(marks, "marks", observe):
        build.build(args.out.resolve(), guarded=True, public=True, marked=True)
