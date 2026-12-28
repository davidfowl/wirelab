"""Two controls and one prospective watcher. Only the trace is switchable."""
from hashlib import sha256
from pathlib import Path
import sys

from tests.server.admission.handover.window import preimage
from ..build import instrument, probe, ROOT, with_output
from ...watch.build import policy

change = probe.change


def extend(source, trace):
    source = policy(source, "bounded")
    source = change(source, "priv fn protected_wait(since: u64, moved: u64, now: u64) -> bool {",
                    "priv fn protected_wait(since: u64, moved: u64, now: u64, mode: u16) -> bool {")
    source = change(source, "    moved != 0 && moved >= since && now - since < 600000000",
                    """    if mode == 0 || moved == 0 || moved < since { return false }
    now - since < 600000000 || (mode == 2 && (now < moved || now - moved < 400000000))""")
    source = change(source, "protected_wait(since, moved, now)",
                    "protected_wait(since, moved, now, mode)")
    source = change(source, "mut state: Watch, now: u64) needs { std.sys.Net, std.sys.Poll, std.sys.Clock } {\n    let moved",
                    "mut state: Watch, now: u64, mode: u16) needs { std.sys.Net, std.sys.Poll, std.sys.Clock } {\n    let moved")
    arg = "options.mode" if trace else "2"
    source = change(source, "make_room(listener, mut state, now)", f"make_room(listener, mut state, now, {arg})")
    source = change(source, "longest(table, now, quiet, moved)", "longest(table, now, quiet, moved, mode)", 2)
    return change(source, "quiet: u64, moved: u64) -> Option<u64>",
                  "quiet: u64, moved: u64, mode: u16) -> Option<u64>")


def trace(source):
    source = with_output(source, ["make_room", "give_up"])
    source = change(source, "mode: u16) -> Option<u64>", "mode: u16) -> (Option<u64>, u64)")
    source = change(source, "{ return .None }\n    found\n}", "{ return (.None, since) }\n    (found, since)\n}")
    source = change(source, "let (oldest, seated) =", "let (result, seated) =")
    source = change(source, "    if oldest is .None ||", r"""    let (oldest, since) = result
    if since != NEVER {
        let permit: u64 = if oldest is .Some(_) { 1 } else { 0 }
        std.sys.Stdio.write_out("N $mode $now $moved $since $permit\n") ?? ()
    }
    if oldest is .None ||""")
    source = change(source, "let found = longest(", "let (found, _) = longest(")
    source = change(source, "give_up(listener, mut table, place)", "give_up(listener, mut table, place, now, moved)")
    source = change(source, "place: u64) -> Option<Guest> needs { std.sys.Stdio,",
                    "place: u64, now: u64, moved: u64) -> Option<Guest> needs { std.sys.Stdio,")
    return change(source, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r"""    let began = guest.began
    let since = guest.since
    let before = std.sys.Clock.now()
    if ready_now(guest.peer) {
        let after = std.sys.Clock.now()
        std.sys.Stdio.write_out("S $place $began $since $moved $now $before $after\n") ?? ()
        return .Some(move guest)
    }
    vacate(listener, mut table, move guest)
    let after = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $since $moved $now $before $after\n") ?? ()
    .None""")


def build(dest, traced):
    preimage.prepare(dest)
    lib = dest / "src/blood"
    if traced:
        instrument(dest)
        listener = lib / "listener.blood"
        listener.write_text(change(listener.read_text(), "pub struct ServerOptions {",
                                   "pub struct ServerOptions {\n    pub mode: u16 = 0,"))
        app = dest / probe.HELLO / "main.blood"
        app.write_text(change(app.read_text(), "        let .Some(app) = wire.project", r"""        if args.len() != 4 { return 2 }
        options.mode = std.num.parse_u16(args[3]) catch {
            std.Malformed { .. } => return 2,
            std.Overflow {} => return 2,
        }
        let mode = options.mode
        std.sys.Stdio.write_out("M $mode\n")?
        let .Some(app) = wire.project"""))
    path = lib / "room.blood"
    source = extend(path.read_text(), traced)
    path.write_text(trace(source) if traced else source)
    print("watcher", sha256(path.read_bytes()).hexdigest(), flush=True)
    binary = probe.compile_example(dest)
    print(dest.name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), sys.argv[2:] != ["--plain"])
