"""Connect the armed listener's final poll and worker close to each accepted slot."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, build, marks, release_move, reservation, seat_build
from ..switch_build import change


def observe(root, src):
    marks.preimage.trace_output(root, departures=True)
    src = marks.with_output(marks.output(src), [
        "guard_watch", "guard_open", "keep_for_workers", "keep_watch",
        "make_room", "grouped_room", "coordinated", "give_up", "accept_some", "accept_clients",
    ])
    src = change(src, """part: u64) needs { std.sys.Stdio, std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } fails { std.sys.IoError } {
    provide { NoPeerAddress } {""",
                 """part: u64) needs { std.sys.Stdio, std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks, PeerAddress } fails { std.sys.IoError } {""")
    src = change(src, "        serve_forever(move listener, options, app, budget)\n    }\n}",
                 "        serve_forever(move listener, options, app, budget)\n}")
    src = change(src, "priv linear struct Guest {", """priv linear struct Guest {
    watch_id: u64 = 0,""")
    src = change(src, "        let watched = try watch(mut state.poll, peer, place)",
                 """        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        let watched = try watch(mut state.poll, peer, place)""")
    src = change(src, "            filled_slot(table)", """            let part = table.part
            guest.watch_id = part
            filled_slot(table)""")
    prefix, accept = src.split("priv fn accept_some(")
    src = prefix + "priv fn accept_some(" + change(accept, "if watched is .Err(_) { vacate(listener, mut table, move guest) } else { sit(mut table, move guest) }",
                 r'''if watched is .Err(_) { vacate(listener, mut table, move guest) } else {
                sit(mut table, move guest)
                let at = std.sys.Clock.now()
                std.sys.Stdio.write_out("A $part $place $now $remote $at\n") ?? ()
            }''')
    src = change(src, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let part = table.part
    let began = guest.began
    let since = guest.since
    let before = std.sys.Clock.now()
    if ready_now(guest.peer) {
        let at = std.sys.Clock.now()
        std.sys.Stdio.write_out("S $part $place $began $since $before $at\n") ?? ()
        return .Some(move guest)
    }
    vacate(listener, mut table, move guest)
    let at = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $part $place $began $since $before $at\n") ?? ()
    .None''')
    src = change(src, "priv linear struct Visit {", "priv linear struct Visit {\n    offered_at: u64 = 0,")
    application = root / "src/blood/application.blood"
    offer = "                    req.close = hand_over(full, index, began, i + 1 >= FAIR_REQUESTS, peer, mut rx)"
    application.write_text(change(application.read_text(), offer,
                                  offer + "\n                    if req.close { visit.offered_at = i + 1 }"))
    path = root / "src/blood/shutdown.blood"
    text = path.read_text()
    point = "    if !visit.parked { begin_close(listener, mut guest, options, std.sys.Clock.now()) }"
    path.write_text(change(text, point, point + r'''
    if visit.offered_at != 0 {
        let part = guest.watch_id
        let place = guest.place
        let accepted = guest.began
        let used = visit.offered_at
        let at = std.sys.Clock.now()
        std.sys.Stdio.write_out("C $part $place $accepted $used $at\n") ?? ()
    }'''))
    return src


def compile_host(binary):
    candidate, guard = build.candidate, reservation.guard
    with patch.object(build, "candidate", lambda src, first: armed_idle.armed(candidate(src, first))), \
            patch.object(reservation, "guard", lambda src: release_move.room(guard(src))), \
            patch.object(seat_build, "observe", observe):
        seat_build.compile_host(binary)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compile_host(parser.parse_args().binary)
