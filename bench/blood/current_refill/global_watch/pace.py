"""Defer an unproductive pressure scan, bounded by the protection edge."""
from ..switch_build import change


def pace(src):
    src = change(src, "priv struct Election {", """priv struct Election {
    wake: u64 = 0,""")
    src = change(src, "    let pick = choose(dir, now, patience(turn.moved, now))", """    let pick = choose(dir, now, patience(turn.moved, now))
    if pick.full {
        if pick.eligible == 0 {
            turn.wake = now + CROWD_INTERVAL_NS
        } else if protected_wait(pick.oldest, turn.moved, now) {
            turn.wake = now + next_idle_check(now - pick.oldest)
        }
    }""")
    src = change(src, "    let place = elect(dir,", """    turn.wake = 0
        let place = elect(dir,""")
    start, rest = src.split("priv fn reserve_turn(")
    reserve, end = rest.split("priv fn history(")
    reserve = change(reserve, "-> u64 {", "-> (u64, u64) {")
    reserve = reserve.replace("return NEVER", "return (NEVER, 0)")
    reserve = change(reserve, "\n        place\n", "\n        (place, turn.wake)\n")
    src = start + "priv fn reserve_turn(" + reserve + "priv fn history(" + end
    start, rest = src.split("priv fn coordinated(")
    coord, end = rest.split("priv fn grouped_room(")
    coord = change(coord, "(Option<Guest>, bool)", "(Option<Guest>, bool, u64)")
    coord = change(coord, "else { return (Option<Guest>.None, false) }",
                   "else { return (Option<Guest>.None, false, 0) }")
    coord = change(coord, "let place = copy.with", "let (place, wake) = copy.with")
    coord = change(coord, "if place == NEVER { return (Option<Guest>.None, false) }",
                   "if place == NEVER { return (Option<Guest>.None, false, wake) }")
    coord = change(coord, "(move next, freed)", "(move next, freed, 0)")
    end = change(end, "let (called, freed) =", "let (called, freed, wake) =")
    end = change(end, "    if move called is", """    if wake > now { state.crowd = wake }
    if move called is""")
    return start + "priv fn coordinated(" + coord + "priv fn grouped_room(" + end


def align(src):
    """Leave busy scans alone. Sleep only across protected or confirmed waits."""
    src = change(pace(src), """        if pick.eligible == 0 {
            turn.wake = now + CROWD_INTERVAL_NS
        } else if protected_wait(pick.oldest, turn.moved, now) {""",
                 """        if pick.eligible != 0 && protected_wait(pick.oldest, turn.moved, now) {""")
    return change(src, "        (place, turn.wake)", """        if turn.slot != NEVER && turn.until > now && turn.until - now <= GRACE_NS {
            turn.wake = turn.until
        }
        (place, turn.wake)""")
