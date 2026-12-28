"""Observe pressure decisions on a public example without changing their predicates."""
from ..switch_build import change, preimage, with_output


def output(text):
    return change(text, "needs { std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks }",
                  "needs { std.sys.Stdio, std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks }")


def marks(root, src):
    preimage.trace_output(root)
    src = with_output(output(src), ["guard_watch", "guard_open", "keep_for_workers",
                                    "keep_watch", "make_room", "grouped_room"])
    src = change(src, 'priv struct Election {', '''priv struct Decision {
    event: u64 = 0,
    stamp: u64 = 0,
    key: u64 = 0,
    epoch: u64 = 0,
    moved: u64 = 0,
}

priv struct Election {''')
    head, reserve = src.split("priv fn reserve_turn(")
    reserve, tail = reserve.split("priv fn history(")
    reserve = change(reserve, "-> u64 {", "-> (u64, Decision) {")
    reserve = reserve.replace("return NEVER", "return (NEVER, Decision {})")
    reserve = change(reserve, "        place\n", """        let event: u64 = if place != NEVER { 2 } else if turn.slot != NEVER && turn.until == now + GRACE_NS { 1 } else { 0 }
        let key = if place != NEVER { part * width + place } else { turn.slot }
        (place, Decision { event, stamp: turn.since, key, epoch: before, moved: turn.moved })
""")
    src = head + "priv fn reserve_turn(" + reserve + "priv fn history(" + tail
    src = change(src, "-> (Option<Guest>, bool) needs { std.sys.Net, std.sys.Poll, std.sys.Clock }",
                 "-> (Option<Guest>, bool, Decision) needs { std.sys.Net, std.sys.Poll, std.sys.Clock }")
    src = change(src, "else { return (Option<Guest>.None, false) }",
                 "else { return (Option<Guest>.None, false, Decision {}) }")
    src = change(src, "let place = copy.with", "let (place, mark) = copy.with")
    src = change(src, "if place == NEVER { return (Option<Guest>.None, false) }",
                 "if place == NEVER { return (Option<Guest>.None, false, move mark) }")
    src = change(src, "(move next, freed)", "(move next, freed, move mark)")
    before, after = src.split("priv fn grouped_room(")
    src = before + "priv fn grouped_room(" + change(after, "let (called, freed) =", "let (called, freed, mark) =")
    return change(src, "        coordinated(listener, mut table, now)\n    }", r'''        coordinated(listener, mut table, now)
    }
    let Decision { event, stamp, key, epoch, moved } = move mark
    if event != 0 {
        let finish = std.sys.Clock.now()
        let result: u64 = if freed { 1 } else { 0 }
        std.sys.Stdio.write_out("$event $now $finish $stamp $key $epoch $moved $result\n") ?? ()
    }''')
