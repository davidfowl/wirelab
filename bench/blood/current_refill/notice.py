"""Keep a watch notice through an actual handover. Delay only the next pressure scan."""
from argparse import ArgumentParser
from pathlib import Path

from tests.server.admission.handover.window import preimage
from tests.server.admission.handover.window.watch.observe import with_output
from . import edge, spacing

change = edge.change
RENEW = {"renew": "528a97190f23ea85967633a82d6e1886b91e4c25d4392be7c7aea1f97d7d39f8"}
PINS = {
    "immediate": "88432d6e0eec25562efddfcb0baec4109ffe838faac00efb5e73b3f1a75af824",
    "delayed": "b7f106b1f6cc194bbc764af9196a75adf8d4965fb6e6e03a66bfcc73cfd22f78",
    "fresh": "d88148b6087a85119542de5064c46f7710b18cfed89bb3f7165fc8ab4e3c0d16",
}


def candidate(room, fresh):
    room = edge.candidate(room, True)
    if not fresh:
        return room
    room = change(room, "    noticed: bool = false,", """    noticed: bool = false,
    notice_move: u64 = 0,
    notice_departures: u64 = 0,""")
    return change(room, """    if !state.noticed {
        state.noticed = true""", """    if !state.noticed || state.notice_move != moved || state.notice_departures != observed {
        state.noticed = true
        state.notice_move = moved
        state.notice_departures = observed""")


def diagnostic(name, room):
    room = with_output(candidate(room, name == "fresh"),
                       ["guard_watch", "guard_open", "keep_for_workers", "keep_watch", "make_room"])
    # The first owner is older than the next by 110 ms. The test requests
    # the second scan at the second oldest idle age of 930 ms. No change
    # to eligibility, the worker or the decision at that scan.
    delay = "" if name == "immediate" else """
        if moved == 0 {
            let second = listener.room.table.with { table =>
                let first = NEVER
                let other = NEVER
                for i in 0..table.seats.len() {
                    if table.seats[i] is .Some(guest) {
                        if guest.since < first {
                            other = first
                            first = guest.since
                        } else if guest.since < other { other = guest.since }
                    }
                }
                other
            }
            if second < NEVER { state.crowd = second + 930000000 }
        }"""
    room = change(room, """        state.crowd = now + GRACE_NS
        return""", "        state.crowd = now + GRACE_NS" + delay + r'''
        let due = state.crowd
        std.sys.Stdio.write_out("N $now $moved $observed $due\n") ?? ()
        return''')
    room = change(room, "    if eligible == 0 || !is_full(listener)", r'''    if state.noticed {
        std.sys.Stdio.write_out("R $now $moved $observed $eligible\n") ?? ()
    }
    if eligible == 0 || !is_full(listener)''')
    return change(room, "    state.noticed = false\n    state.crowd = now + CROWD_INTERVAL_NS",
                  r'''    std.sys.Stdio.write_out("C $now $moved $observed $eligible\n") ?? ()
    state.noticed = false
    state.crowd = now + CROWD_INTERVAL_NS''')


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ordinary", action="store_true")
    args = parser.parse_args()
    if args.ordinary:
        spacing.build_variants(args.folder.resolve(), RENEW, lambda _, room: candidate(room, True))
    else:
        spacing.build_variants(args.folder.resolve(), PINS, diagnostic, prepare=preimage.trace_output)
