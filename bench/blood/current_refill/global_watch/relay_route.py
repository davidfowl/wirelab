"""Direct each hint to one neighbor while retaining four entries in all."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating, relay, relay_marks
from ..switch_build import change


def neighbor(i):
    return (i + 1) % 4


def route(src):
    before, helpers = src.split("priv fn helper<")
    body, serve = helpers.split("pub fn listen_four<")
    channel = "std.sync.Channel<RelayHint>"
    body = change(body, f"hints: {channel}", f"inbox: {channel}, hints: {channel}")
    body = change(body, "try hints.recv()", "try inbox.recv()")
    serve = change(serve, "        let hints = std.sync.Channel.new<RelayHint>(4)",
                   "\n".join(f"        let box{i} = std.sync.Channel.new<RelayHint>(1)" for i in range(4)))
    for i, name in enumerate("pqrs"):
        call, = (line for line in serve.splitlines() if f"let {name} = fork {{ helper(" in line)
        serve = change(serve, call, change(call, "budget.free, hints)", f"budget.free, box{i}, box{neighbor(i)})"))
        serve = change(serve, f"budget.free, {i}, hints)", f"budget.free, {i}, box{i})")
    for line in ("            std.sync.Channel.close(hints)",
                 "        std.sync.Channel.close_drain(move hints) { move _item => () }"):
        serve = change(serve, line, "\n".join(line.replace("hints", f"box{i}") for i in range(4)))
    return before + "priv fn helper<" + body + "pub fn listen_four<" + serve


def stamp(src):
    # Only the diagnostic store carries the sender. Four denotes a donor.
    src = change(src, "budget: u64, parent: u64 }", "budget: u64, parent: u64, sender: u64 }")
    src = change(src, "count: u64, parent: u64)", "count: u64, parent: u64, sender: u64)")
    src = change(src, "budget: count, parent }", "budget: count, parent, sender }")
    src = change(src, "offer_relay(hints, part, count, 0)", "offer_relay(hints, part, count, 0, 4)")
    src = change(src, "left), hint.budget)", "left), hint.budget, worker)")
    src = change(src, "let parent = hint.parent", "let parent = hint.parent\n        let sender = hint.sender")
    return change(src, "$worker $part", "$sender $worker $part")


def build(binary, marked):
    if marked:
        original = relay_marks.marked
        with patch.object(relay_marks, "marked", lambda src: stamp(route(original(src)))):
            relay_marks.build(binary)
    else:
        original = relay.workers
        with patch.object(relay, "workers", lambda src: route(original(src))):
            relay.compile_host(binary)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    build(args.binary, args.marked)
