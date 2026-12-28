"""Generate a four-watch store with four dedicated and four floating workers."""
from argparse import ArgumentParser
from pathlib import Path

from . import batch, build
from ..switch_build import change


def host(src):
    before, rest = src.split("            let a = fds[0]\n            let b = fds[1]")
    _, after = rest.split("        }\n        0\n")
    return """
priv fn four(fds: view Vec<u32>, options: wire.ServerOptions, app: Store, budget: view wire.RequestBodyBudget, group: view std.sync.Shared<wire.Directory>) needs { std.sys.Net, std.sys.Clock, std.sys.Poll, std.tasks.Tasks } {
    let result = try wire.listen_four(fds, options, app, budget, group)
    assert result is .Ok(_)
}
""" + before + """            let options = wire.ServerOptions { workers: 2, connections: capacity / 4 }
            four(fds, options, app, budget, group)
        }
        0
""" + after


def room(src):
    src = batch.batch(src)
    src = change(src, "    due: Vec<Guest>,", "    due: Vec<Guest>,\n    offers: u64 = 0,")
    return change(src, """        state.events.clear()
        return clients""", """        state.offers = offers(state.due.len())
        state.events.clear()
        return clients""")


def workers(src):
    # Change only the forever store in the four-watch arm.
    _, rest = src.split("priv fn room_workers<")
    body = rest[rest.index("    if index == 0 { start_watch(listener, options) }"):rest.index("// Without a poll set")]
    body = change(body, "if index == 0 { start_watch(listener, options) }", "start_watch(listener, options)")
    body = change(body, "with_watch(listener, options, control, move watch)",
                  "with_hints(listener, options, control, move watch, part, hints)")
    _, rest = src.split("priv fn with_watch(")
    watching = "priv fn with_hints(" + rest[:rest.index("priv fn take_job(")]
    watching = change(watching, "move watch: Watch)", "move watch: Watch, part: u64, hints: std.sync.Channel<u64>)")
    watching = change(watching, """                set_aside(listener, move state, std.sys.Clock.now())
                if !quick""", """                let count = if quick { state.offers } else { 0 }
                state.offers = 0
                set_aside(listener, move state, std.sys.Clock.now())
                for _ in 0..count {
                    if (hints.try_send(part)) is .Err(_) { break }
                }
                if !quick""")
    template = Path(__file__).with_name("floating.blood.in").read_text()
    return src + "\n" + watching + template + body


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    build.build(args.out.resolve(), guarded=True, floating=True, check=args.check)
