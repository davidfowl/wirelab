"""Capture watch and worker times without changing the two readiness decisions."""
from .....build import instrument, change
from ......watch.observe import with_output


def record(dest):
    instrument(dest)
    room = dest / "src/blood/room.blood"
    source = with_output(room.read_text(), ["accept_some", "make_room", "give_up"])
    source = change(source, "    if full && now >= state.crowd {", """    let scan = now
    let checking = full && now >= state.crowd
    if checking {""")
    source = change(source, "        state.noticed = true", r'''        std.sys.Stdio.write_out("N $now $moved\n") ?? ()
        state.noticed = true''')
    source = change(source, "    let filled: u64 = 0", r'''    std.sys.Stdio.write_out("T $now $share\n") ?? ()
    let filled: u64 = 0''')
    source = change(source, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let began = guest.began
    let poll = std.sys.Clock.now()
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let released = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $poll $released\n") ?? ()
    .None''')
    call = "    let _ = std.sys.Poll.wait(mut state.poll, mut state.events, wait) ?? 0"
    source = change(source, call, """    let entered = std.sys.Clock.now()
""" + call + r'''
    if checking && wait is .Some(delay) {
        let woke = std.sys.Clock.now()
        std.sys.Stdio.write_out("P $scan $now $until $delay $entered $woke\n") ?? ()
    }''')
    room.write_text(source)
