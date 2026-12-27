"""Trace final polls and admission identities in a disposable refill build."""
from hashlib import sha256
from pathlib import Path
import sys

from tests.server.admission.handover.window import preimage
from tests.server.admission.handover.window.watch.batch.build import ROOT, patch, probe
from tests.server.admission.handover.window.watch.observe import with_output


def build(dest):
    preimage.prepare(dest)
    change = probe.change
    # PeerAddress.lookup records the source port, retaining the default zero cap.
    app = dest / probe.HELLO / "main.blood"
    main = change(app.read_text(), """        if options.max_connections_per_address == 0 {
            wire.listen(options, app)?
        } else {
            provide { Posix, HostAddress } {""", """        provide { Posix, HostAddress } {""")
    app.write_text(change(main, """                budget.listen_with_addresses(.None, options, app)?
            }
        }""", """                budget.listen_with_addresses(.None, options, app)?
        }"""))

    for file in ("listener", "shutdown"):
        path = dest / f"src/blood/{file}.blood"
        source = path.read_text()
        for line in source.splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn with_watch(")):
                source = change(source, line, change(line, "needs { ", "needs { std.sys.Stdio, "))
        path.write_text(source)
    path = dest / "src/blood/room.blood"
    candidate = patch(path.read_text(), wide=True)
    print("candidate", sha256(candidate.encode()).hexdigest(), flush=True)
    source = with_output(candidate, ["guard_watch", "guard_open", "keep_for_workers", "keep_watch",
                                     "make_room", "give_up", "accept_clients", "accept_some"])
    source = change(source, "        let watched = try watch(", """        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        let watched = try watch(""")
    source = change(source, "else { sit(mut table, move guest) }", r'''else {
                sit(mut table, move guest)
                let stamp = std.sys.Clock.now()
                std.sys.Stdio.write_out("A $place $now $remote $stamp\n") ?? ()
            }''')
    source = change(source, "    state.noticed = false\n    state.crowd = now + CROWD_INTERVAL_NS",
                    "    let due = state.crowd\n    state.noticed = false\n    state.crowd = now + CROWD_INTERVAL_NS")
    source = change(source, "give_up(listener, mut table, place)", "give_up(listener, mut table, place, due, now, moved)")
    source = change(source, "priv fn give_up(listener: Acceptor, mut table: Table, place: u64)",
                    "priv fn give_up(listener: Acceptor, mut table: Table, place: u64, due: u64, turn: u64, moved: u64)")
    # No output, lookup or other probe between the readiness test and vacate.
    source = change(source, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let began = guest.began
    let since = guest.since
    let before = std.sys.Clock.now()
    if ready_now(guest.peer) {
        let stamp = std.sys.Clock.now()
        std.sys.Stdio.write_out("S $place $began $since $moved $due $turn $before $stamp\n") ?? ()
        return .Some(move guest)
    }
    vacate(listener, mut table, move guest)
    let stamp = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $since $moved $due $turn $before $stamp\n") ?? ()
    .None''')
    path.write_text(source)
    binary = probe.compile_example(dest)
    print("diagnostic", sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
