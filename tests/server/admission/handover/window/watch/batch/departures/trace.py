"""Record slot changes under the table lock, only in the disposable diagnostic."""
from pathlib import Path
import sys

from tests.server.admission.handover.window import preimage
from ..build import ROOT, patch, probe
from ...observe import with_output


def build(dest):
    preimage.prepare(dest)
    # Carry the extra output capability from main through both call paths.
    for filename in ("listener", "shutdown"):
        path = dest / f"src/blood/{filename}.blood"
        source = path.read_text()
        for line in source.splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<",
                                "priv fn with_watch(", "priv fn visit_guest<")):
                source = probe.change(source, line, probe.change(line, "needs { ", "needs { std.sys.Stdio, "))
        path.write_text(source)
    path = dest / "src/blood/room.blood"
    source = with_output(patch(path.read_text(), wide=True),
                         ["guard_watch", "guard_open", "keep_for_workers", "keep_watch",
                          "make_room", "give_up", "accept_clients", "accept_some",
                          "vacate", "sweep", "put_back", "call", "welcome", "look_at_clock", "check_clock"])
    # Distinguish give_up from all other releases at the actual call site.
    source = probe.change(source, "vacate(listener, mut table, move guest)",
                          "vacate(listener, mut table, move guest, false)", 4)
    source = probe.change(source, "vacate(listener, mut table, move guest, false)\n    .None",
                          "vacate(listener, mut table, move guest, true)\n    .None")
    source = probe.change(source, "priv fn vacate(listener: Acceptor, mut table: Table, move guest: Guest)",
                          "priv fn vacate(listener: Acceptor, mut table: Table, move guest: Guest, forced: bool)")
    source = probe.change(source, "    leave_place(listener, place)", r'''    leave_place(listener, place)
    let stamp = std.sys.Clock.now()
    let kind = if forced { "R" } else { "D" }
    std.sys.Stdio.write_out("$kind $place $stamp\n") ?? ()''')
    source = probe.change(source, "else { sit(mut table, move guest) }",
                          r'''else {
                sit(mut table, move guest)
                let stamp = std.sys.Clock.now()
                std.sys.Stdio.write_out("A $place $stamp\n") ?? ()
            }''')
    path.write_text(source)
    print(probe.compile_example(dest))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
