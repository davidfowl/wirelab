"""Bound the total queue to four guests and let any helper take the next one."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating
from ..switch_build import change


def workers(src, marked=False):
    before, tail = src.split("priv fn with_hints(")
    watch, tail = tail.split("// The mutex serializes the pop")
    _, rest = tail.split("priv fn section(")
    watch = change(watch, """                set_aside(listener, move state, std.sys.Clock.now())
                for _ in 0..count {
                    if (hints.try_send(part)) is .Err(_) { break }
                }""", """                fan(mut state, hints, part, count)
                set_aside(listener, move state, std.sys.Clock.now())""")
    body = Path(__file__).with_suffix(".blood.in").read_text()
    body += "\npriv fn with_hints(" + watch + "priv fn section(" + rest
    body = body.replace("Channel<u64>", "Channel<Transfer>")
    body = change(body, "Channel.new<u64>(4)", "Channel.new<Transfer>(4)")
    body = change(body, "move _item => ()", "move item => discard_transfer(move item)")
    return before + (trace(body) if marked else body)


def trace(body):
    for name in ("fan", "helper", "with_hints", "listen_four", "donor"):
        line, = (line for line in body.splitlines() if " fn " + name in line)
        if name == "fan":
            new = line[:-1] + "needs { std.sys.Clock, std.sys.Stdio } {"
        else:
            new = change(line, " needs { ", " needs { std.sys.Stdio, ")
        body = change(body, line, new)
    body = change(body, "    start_watch(listener, options)\n    while true {", """    start_watch(listener, options)
    let serial: u64 = 0
    while true {
        serial += 1""")
    body = change(body, "move watch, part, hints)", "move watch, part, hints, serial)")
    body = change(body, "Channel<Transfer>) -> Step", "Channel<Transfer>, serial: u64) -> Step")
    body = change(body, "fan(mut state, hints, part, count)", "fan(mut state, hints, part, count, serial)")
    body = change(body, "part: u64, count: u64)", "part: u64, count: u64, serial: u64)")
    body = change(body, "part: u64, guest: Guest", "part: u64, serial: u64, offset: u64, sent: u64, guest: Guest")
    body = change(body, "let job = Transfer { part, guest: move guest }", """let seat = guest.place
        let sent = std.sys.Clock.now()
        let job = Transfer { part, serial, offset, sent, guest: move guest }""")
    body = change(body, ".Ok(_) => {},", r'''.Ok(_) => { std.sys.Stdio.write_out("send $part $serial $limit $offset $sent 1 $seat\n") ?? () },''')
    body = body.replace("                restore_guest(mut state, move item)", r'''                std.sys.Stdio.write_out("send $part $serial $limit $offset $sent 0 $seat\n") ?? ()
                restore_guest(mut state, move item)''')
    for i, task in enumerate("pqrs"):
        body = change(body, f"let {task} = fork {{ helper(a,", f"let {task} = fork {{ helper({i}, a,")
    prefix = "priv fn helper<H: ?Discard + Handler + std.Shareable>("
    body = change(body, prefix, prefix + "worker: u64, ")
    body = change(body, "let Transfer { part, guest } = move item", """let Transfer { part, serial, offset, sent, guest } = move item
        let seat = guest.place
        let start = std.sys.Clock.now()""")
    last = "        else { visit_guest(d, options, app, control, budget, move guest) }"
    return change(body, last, last + r"""
        let finish = std.sys.Clock.now()
        std.sys.Stdio.write_out("direct $part $serial $offset $worker $sent $start $seat $finish\n") ?? ()""")


def build(path, marked):
    original, host = floating.workers, floating.host

    def adapter(src):
        text = host(src)
        if marked:
            text = change(text, "group: view std.sync.Shared<wire.Directory>) needs { ",
                          "group: view std.sync.Shared<wire.Directory>) needs { std.sys.Stdio, ")
        return text

    with patch.object(floating, "workers", lambda src: workers(original(src), marked)), \
            patch.object(floating, "host", adapter):
        floating.build.build(path.resolve(), guarded=True, floating=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    build(args.binary, args.marked)
