"""Instrument successful accepts and the first visit only in a disposable example."""
from hashlib import sha256
from pathlib import Path
import sys

from ..build import ROOT, probe
from ..watch.observe import with_output

change = probe.change


def instrument(dest, *, vacancy=False):
    app = dest / probe.HELLO / "main.blood"
    main = change(app.read_text(), """        if options.max_connections_per_address == 0 {
            wire.listen(options, app)?
        } else {
            provide { Posix, HostAddress } {""", """        provide { Posix, HostAddress } {""")
    app.write_text(change(main, """                budget.listen_with_addresses(.None, options, app)?
            }
        }""", """                budget.listen_with_addresses(.None, options, app)?
        }"""))

    lib = dest / "src/blood"
    for name in ("listener", "shutdown"):
        path = lib / f"{name}.blood"
        source = path.read_text()
        for line in source.splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn with_watch(")):
                source = change(source, line, change(line, "needs { ", "needs { std.sys.Stdio, "))
        if name == "shutdown":
            source = change(source, """            .Serve(guest) => {
                visit_guest(""", r"""            .Serve(guest) => {
                if guest.used == 0 {
                    let worker = std.sys.Clock.now()
                    let place = guest.place
                    let began = guest.began
                    std.sys.Stdio.write_out("W $place $began $worker\n") ?? ()
                }
                visit_guest(""")
        path.write_text(source)

    path = lib / "room.blood"
    source = path.read_text()
    writers = ["guard_watch", "guard_open", "keep_for_workers", "keep_watch", "accept_clients"]
    if "priv fn accept_some(" in source:
        # The #303 trial can accept from the middle of a retirement turn.
        writers.extend(["make_room", "accept_some"])
    source = with_output(source, writers)
    source = change(source, "        let accepted = listener.socket.with", """        let took = std.sys.Clock.now()
        let accepted = listener.socket.with""")
    source = change(source, "        let watched = try watch(mut state.poll, peer, place)", r"""        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        std.sys.Stdio.write_out("A $place $now $remote $took\n") ?? ()
        let watched = try watch(mut state.poll, peer, place)""")
    if vacancy:
        # The first vacancy in the table, even when the watch later pops
        # a different place. Keep output off the release path.
        source = change(source, "    strays: Vec<Guest>,", "    freed: u64 = 0,\n    strays: Vec<Guest>,")
        source = change(source, "    leave_place(listener, place)", """    leave_place(listener, place)
    if table.vacant.len() == 1 { table.freed = std.sys.Clock.now() }""")
        source = change(source, "let free: Option<u64> = listener.room.table.with { table => try table.vacant.pop() }",
                        """let (free, freed) = listener.room.table.with { table =>
            let slot: Option<u64> = try table.vacant.pop()
            (slot, table.freed)
        }""")
        source = change(source, "$remote $took", "$remote $took $freed")
    path.write_text(source)


def build(dest, traced, *, vacancy=False):
    probe.prepare(dest, ROOT)
    if traced:
        instrument(dest, vacancy=vacancy)
    binary = probe.compile_example(dest)
    print(dest.name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    for name in sys.argv[2:] or ("trace", "plain"):
        if name not in ("trace", "plain", "vacancy"):
            raise ValueError(name)
        build(work / name, name != "plain", vacancy=name == "vacancy")
