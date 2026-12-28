"""Try one guarded nonblocking accept when a previously full room has space."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, reservation, seat_build
from ..switch_build import change


def room(src):
    src = change(src, "    deferred: bool = false,", """    deferred: bool = false,
    was_full: bool = false,""")
    src = change(src, "    if full && now >= state.crowd {", """    if state.was_full && !full && !listener.room.handed.is_set() && !control.retire.is_set() && !control.is_stopping() && now >= state.rearm && (state.deferred || !(listener.room.table.with { table => ahead(table) })) {
        state.deferred = false
        accept_some(listener, options, mut state, 1)
        next = listener.room.table.with { table => table.next }
        now = std.sys.Clock.now()
    } else if full && now >= state.crowd {""")
    return change(src, "    let crowded = is_full(listener)", """    let crowded = is_full(listener)
    state.was_full = crowded""")


def diagnostic(root, src):
    src = observe_seat(root, src)
    src = change(src, "    was_full: bool = false,", """    was_full: bool = false,
    probing: bool = false,""")
    src = change(src, """        state.deferred = false
        accept_some(listener, options, mut state, 1)""", """        state.deferred = false
        state.probing = true
        accept_some(listener, options, mut state, 1)
        state.probing = false""")
    src = change(src, "    remote: u64 = 0,", "    remote: u64 = 0,\n    probed: u64 = 0,")
    src = change(src, "            guest.remote = remote", """            guest.remote = remote
            guest.probed = if state.probing { 1 } else { 0 }""")
    path = root / "src/blood/shutdown.blood"
    path.write_text(change(path.read_text(), '        std.sys.Stdio.write_out("$remote $eof',
                           '''        let probed = guest.probed
        std.sys.Stdio.write_out("$probed $remote $eof'''))
    return src


observe_seat = seat_build.observe


def compile_host(binary, marked, store):
    guard = reservation.guard
    with patch.object(reservation, "guard", lambda src: room(guard(src))):
        if marked:
            with patch.object(seat_build, "observe", diagnostic):
                seat_build.compile_host(binary)
        else:
            build.build(binary.resolve(), guarded=True, public=not store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--marked", action="store_true")
    mode.add_argument("--store", action="store_true")
    compile_host(**vars(parser.parse_args()))
