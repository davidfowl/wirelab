"""Follow slow-path worker notifications by room and watch publication."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, marks, service_build
from ..switch_build import change


def room(src):
    src = change(src, "    due: Vec<Guest>,", "    due: Vec<Guest>,\n    turn: u64 = 0,")
    src = change(src, "    let holder: Option<Watch> = .Some(move watch)",
                 "    watch.turn += 1\n    let holder: Option<Watch> = .Some(move watch)")
    src = change(src, "    Look,", "    Look,\n    Tagged { part: u64, turn: u64 },")
    src = change(src, "        .Look => {},", "        .Look => {},\n        .Tagged { .. } => {},")
    src = change(src, "priv linear struct Guest {", """priv linear struct Guest {
    room_id: u64 = 0,
    popped: u64 = 0,
    estimate: u64 = 0,
    signal: u64 = 0,""")
    src = change(src, "            filled_slot(table)",
                 "            guest.room_id = table.part\n            filled_slot(table)")
    return src + "\n" + room_for_send(src)


def room_for_send(src):
    # Report the real send result, including either kind of failed send.
    send = src[src.index("priv fn send_job("):src.index("priv fn drop_job(")]
    tagged = change(send, "fn send_job(listener: Acceptor, move job: Job) needs",
                    "fn send_tagged(listener: Acceptor, move job: Job) -> u64 needs")
    tagged = change(tagged, ".Ok(_) => {},", ".Ok(_) => 1,")
    for code, case in enumerate(("Full", "Closed"), 2):
        tagged = change(tagged, f".Err(.{case} {{ item }}) => drop_job(move item),",
                        f".Err(.{case} {{ item }}) => {{\n            drop_job(move item)\n            {code}\n        }},")
    return tagged


def workers(src):
    src = change(src, "    if index == 0 { start_watch(listener, options) }", """    let part = listener.room.table.with { table => table.part }
    let pending: u64 = 0
    if index == 0 { start_watch(listener, options) }""")
    src = change(src, "        let found = match (take_up(listener)) {", r"""        let current = take_up(listener)
        if pending != 0 {
            let seen = if current is .Some(w) { w.turn } else { 0 }
            std.sys.Stdio.write_out("take $part $pending $seen\n") ?? ()
            pending = 0
        }
        let found = match move current {""")
    src = change(src, "=> without_watch(listener),", "=> without_watch(listener, mut pending),")
    src = change(src, "priv fn without_watch(listener: Acceptor)",
                 "priv fn without_watch(listener: Acceptor, mut pending: u64)")
    src = change(src, "        .Ok(.Look) => .Again,", """        .Ok(.Look) => .Again,
        .Ok(.Tagged { turn, .. }) => {
            pending = turn
            .Again
        },""")
    src = change(src, "let left = take_job(listener)", "let left = take_job(listener, 1)")
    src = change(src, "match (take_job(listener))", "match (take_job(listener, 0))")
    src = change(src, "priv fn take_job(listener: Acceptor) -> Step {",
                 "priv fn take_job(listener: Acceptor, ending: u64) -> Step needs { std.sys.Stdio } {")
    src = change(src, "            .Look => {},", r"""            .Look => {},
            .Tagged { part, turn } => {
                std.sys.Stdio.write_out("drain $part $turn $ending\n") ?? ()
            },""")
    src = change(src, "        let quick = listener.room.cost.load(.Relaxed) <= QUICK_NS", """        let estimate = listener.room.cost.load(.Relaxed)
        let quick = estimate <= QUICK_NS""")
    src = change(src, """                set_aside(listener, move state, std.sys.Clock.now())
                if !quick && listener.room.free.load(.SeqCst) > 0 { send_job(listener, .Look) }""",
                 """                let turn = state.turn + 1
                set_aside(listener, move state, std.sys.Clock.now())
                if !quick && listener.room.free.load(.SeqCst) > 0 {
                    guest.signal = send_tagged(listener, .Tagged { part: guest.room_id, turn })
                }
                guest.popped = turn
                guest.estimate = estimate""")
    # Keep formatting outside the measured visit and clear tags before return.
    start = src.index("    if visit.requests != 0 {")
    end = src.index("    leave_nest(mut visit)", start)
    log = change(src[start:end], "    if visit.requests != 0 {", """    let part = guest.room_id
    let turn = guest.popped
    let cost = guest.estimate
    let sent = guest.signal
    guest.popped = 0
    guest.estimate = 0
    guest.signal = 0
    if visit.requests != 0 || sent != 0 {""")
    log = change(log, 'write_out("$accepted', 'write_out("visit $part $turn $cost $sent $accepted')
    src = src[:start] + src[end:]
    return change(src, "    let Visit { .. } = move visit", log + "    let Visit { .. } = move visit")


def observe(root, src):
    src = service_build.observe(root, src)
    path = root / "src/blood/shutdown.blood"
    path.write_text(workers(path.read_text()))
    return room(src)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with patch.object(marks, "marks", observe):
        build.build(args.binary.resolve(), guarded=True, public=True, marked=True)
