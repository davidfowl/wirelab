"""Keep confirmation with the same oldest peer at the first retirement."""
from argparse import ArgumentParser
from pathlib import Path

from .notice import candidate, change, preimage, spacing, with_output

MARKED = {"generation": "5e4bbf65c013a637a834164314c1277dbf51ae9af5e51c698180efbd6c48c6c5", "identity": "4f3a5fef313a0b1cd76a84cdc74d51c8082d449818337e38ddf1270a1ef209e3"}
PLAIN = {"stable": "e6fbe033bb1507c76242ecd37bf5a3947a96273a1628d740759cc4e54e163530"}


def switch(room, *, same, trace):
    room = candidate(room, True)
    if not same and not trace:
        return room
    room = change(room, "let (eligible, observed, delay) =", "let (eligible, observed, delay, leader, stamp) =")
    room = change(room, "let (count, wait) = idle_count", "let (count, wait, leader, stamp) = idle_count")
    room = change(room, "(count, table.departures, wait)", "(count, table.departures, wait, leader, stamp)")
    room = change(room, "moved: u64) -> (u64, u64) {\n    let count: u64 = 0",
                  "moved: u64) -> (u64, u64, u64, u64) {\n    let leader = NEVER\n    let count: u64 = 0")
    room = change(room, "if guest.since < since { since = guest.since }",
                  "if guest.since < since { since = guest.since\n                leader = i }")
    room = change(room, "return (0, next_idle_check(now - since))", "return (0, next_idle_check(now - since), leader, since)")
    room = change(room, "(count, CROWD_INTERVAL_NS)", "(count, CROWD_INTERVAL_NS, leader, since)")
    if same:
        room = change(room, "    notice_departures: u64 = 0,", """    notice_departures: u64 = 0,
    notice_place: u64 = NEVER,
    notice_since: u64 = NEVER,""")
        room = change(room, "state.notice_departures != observed {", """state.notice_departures != observed ||
        state.notice_place != leader || state.notice_since != stamp {""")
        room = change(room, "        state.notice_departures = observed", """        state.notice_departures = observed
        state.notice_place = leader
        state.notice_since = stamp""")
        room = change(room, "let found = longest(table, now, quiet, moved)",
                      "let found = longest(table, now, quiet, moved, filled, leader, stamp)")
        room = change(room, "quiet: u64, moved: u64) -> Option<u64>", """quiet: u64, moved: u64,
                filled: u64, leader: u64, stamp: u64) -> Option<u64>""")
        room = change(room, "    if found is .Some(_) && protected_wait(since, moved, now) { return .None }",
                      """    if found is .Some(place) {
        if filled == 0 && (place != leader || since != stamp) { return .None }
        // For subsequent retirements, the batch had a grace interval,
        // but no per-peer observation. Respect the same idle age floor.
        if moved != 0 && moved >= since && now - since < 925000000 + GRACE_NS { return .None }
    }""")
    if not trace:
        return room
    room = with_output(room, ["guard_watch", "guard_open", "keep_for_workers", "keep_watch", "make_room"])
    room = change(room, "let (eligible, observed, delay, leader, stamp) =",
                  "let (eligible, observed, delay, leader, stamp, partial) =")
    room = change(room, "        (count, table.departures, wait, leader, stamp)", """        let partial: u64 = 0
        for i in 0..table.seats.len() {
            if table.seats[i] is .Some(peer) && peer.head.len() > 0 { partial += 1 }
        }
        (count, table.departures, wait, leader, stamp, partial)""")
    room = change(room, "    if eligible == 0 || !is_full(listener)", r'''    if state.noticed {
        std.sys.Stdio.write_out("R $now $moved $observed $leader $stamp $partial\n") ?? ()
    }
    if eligible == 0 || !is_full(listener)''')
    room = change(room, "        state.crowd = now + GRACE_NS", r'''        state.crowd = now + GRACE_NS
        std.sys.Stdio.write_out("N $now $moved $observed $leader $stamp $partial\n") ?? ()''')
    return change(room, "    state.noticed = false\n    state.crowd = now + CROWD_INTERVAL_NS",
                  r'''    std.sys.Stdio.write_out("C $now $moved $observed $leader $stamp $partial\n") ?? ()
    state.noticed = false
    state.crowd = now + CROWD_INTERVAL_NS''')


def build(folder, plain):
    pins = PLAIN if plain else MARKED
    spacing.build_variants(folder, pins, lambda name, text: switch(
        text, same=name != "generation", trace=not plain), prepare=None if plain else preimage.trace_output)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ordinary", action="store_true")
    args = parser.parse_args()
    build(args.folder.resolve(), args.ordinary)
