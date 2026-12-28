"""Instrument successful accepts and the first visit only in a disposable example."""
from hashlib import sha256
from pathlib import Path
import sys

from tests.server.admission.handover.window import preimage
from ..build import ROOT, probe
from ..watch.observe import with_output

change = probe.change


def instrument(dest):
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
    source = with_output(path.read_text(), ["guard_watch", "guard_open", "keep_for_workers",
                                            "keep_watch", "accept_clients"])
    source = change(source, "        let accepted = listener.socket.with", """        let took = std.sys.Clock.now()
        let accepted = listener.socket.with""")
    source = change(source, "        let watched = try watch(mut state.poll, peer, place)", r"""        let remote = match PeerAddress.lookup(peer) {
            .Some(.V4 { port, .. }) => port.to_u64(),
            .Some(.V6 { port, .. }) => port.to_u64(),
            .None => 0,
        }
        std.sys.Stdio.write_out("A $place $now $remote $took\n") ?? ()
        let watched = try watch(mut state.poll, peer, place)""")
    path.write_text(source)


def build(dest, traced):
    preimage.prepare(dest)
    if traced:
        instrument(dest)
    binary = probe.compile_example(dest)
    print(dest.name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    for name in sys.argv[2:] or ("trace", "plain"):
        if name not in ("trace", "plain"):
            raise ValueError(name)
        build(work / name, name == "trace")
