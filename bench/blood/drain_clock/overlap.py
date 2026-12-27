"""Carry two observations of a full queue across a checked one-place refill."""
from ..confirmed_queue.build import base

change = base.seat.change


def apply(code):
    code = change(code, "    first_scan: u64 = 0,", """    first_scan: u64 = 0,
    second_scan: u64 = 0,
    series_move: u64 = 0,
    departures: u64 = 0,""")
    code = change(code, "    if full && now >= state.crowd {", """    if !full { state.noticed = false }
    if full && now >= state.crowd {""")
    code = change(code, "    // A finished reply may make room first.", """    // Use overlapping observations only for the protected cohort.
    // A different move, departure or idle age needs a new pair.
    let overlap = moved != 0 && since <= moved
    if state.noticed && (state.series_move != 0 || overlap) {
        if !overlap || state.series_move != moved || state.departures != observed ||
            since > state.first_scan || protected_wait(since, moved, state.first_scan) {
            state.noticed = false
        } else if state.second_scan == 0 {
            state.second_scan = now
            state.crowd = confirm_after(state.first_scan, now + GRACE_NS / 2)
            return
        }
    }
    // A finished reply may make room first.""")
    code = change(code, "        state.crowd = confirm_after(now, state.turn_floor)", """        state.series_move = if overlap { moved } else { 0 }
        state.departures = observed
        state.second_scan = 0
        state.crowd = if overlap { now + GRACE_NS / 2 } else { confirm_after(now, state.turn_floor) }""")
    code = change(code, "    let share = listener.room.table.with { table => retirement_budget(table, now, quiet) }",
        """    let rolling = state.series_move != 0
    let share = listener.room.table.with { table => retirement_budget(table, now, quiet) }
    if rolling && share > 1 { share = 1 }""")
    code = change(code, "            let found = longest(table, now, quiet, moved)",
        """            let found = longest(table, now, quiet, moved)
            if rolling && found is .Some(selected) && table.seats[selected] is .Some(candidate) &&
                candidate.since != since { return (Option<Guest>.None, false) }""")
    return change(code, "        if requests != 0 || (moved != 0 && since <= moved) {",
        """        if rolling {
            // Only the watcher's own completed refill can advance these stamps.
            state.noticed = rolling
            state.departures = observed + filled
            state.first_scan = state.second_scan
            state.second_scan = now
            state.crowd = confirm_after(state.first_scan, finished + GRACE_NS / 2)
        } else if requests != 0 || (moved != 0 && since <= moved) {""")
