"""Offer hints directly to distinct helpers, with no helper forwarding."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating
from ..switch_build import change

BOXES = ", ".join(f"h{i}: std.sync.Channel<u64>" for i in range(4))
ARGS = ", ".join(f"h{i}" for i in range(4))


def send(marked):
    params = ", serial: u64" if marked else ""
    needs = " needs { std.sys.Stdio, std.sys.Clock }" if marked else ""
    lines = [f"priv fn fan({BOXES}, part: u64, count: u64{params}){needs} {{"]
    for i in range(4):
        lines.append(f"    if count > {i} {{")
        if marked:
            lines.extend(["        let start = std.sys.Clock.now()",
                          f"        let packet = Packet {{ part, serial, start, offset: {i} }}",
                          f"        let sent: u64 = if (h{i}.try_send(packet)) is .Err(_) {{ 0 }} else {{ 1 }}",
                          f'        std.sys.Stdio.write_out("send $part $serial $count {i} $start $sent\\n") ?? ()'])
        else:
            lines.append(f"        let _ = h{i}.try_send(part)")
        lines.append("    }")
    return "\n".join(lines) + "\n}\n"


def workers(src, marked=False):
    before, rest = src.split("priv fn with_hints(")
    channel = "std.sync.Channel<u64>"
    before += "\n" + send(marked)
    watch, tail = rest.split("priv fn offers(")
    watch = change(watch, f"hints: {channel}", BOXES)
    watch = change(watch, """                for _ in 0..count {
                    if (hints.try_send(part)) is .Err(_) { break }
                }""", f"                fan({ARGS}, part, count)")
    service, donor = tail.split("priv fn donor<")
    donor = change(donor, f"hints: {channel}", BOXES)
    donor = change(donor, "move watch, part, hints)", f"move watch, part, {ARGS})")
    service = change(service, "        let hints = std.sync.Channel.new<u64>(4)",
                     "\n".join(f"        let box{i} = std.sync.Channel.new<u64>(1)" for i in range(4)))
    for i, name in enumerate("pqrs"):
        service = change(service, f"let {name} = fork {{ helper(a, b, c, d, options, app, control, budget.free, hints)",
                         f"let {name} = fork {{ helper(a, b, c, d, options, app, control, budget.free, box{i})")
        fields = ", ".join(f"box{(i + offset) % 4}" for offset in range(4))
        service = change(service, f"budget.free, {i}, hints)", f"budget.free, {i}, {fields})")
    for line in ("            std.sync.Channel.close(hints)",
                 "        std.sync.Channel.close_drain(move hints) { move _item => () }"):
        service = change(service, line, "\n".join(line.replace("hints", f"box{i}") for i in range(4)))
    text = before + "priv fn with_hints(" + watch + "priv fn offers(" + service + "priv fn donor<" + donor
    return trace(text) if marked else text


def trace(src):
    # Only the instrumented build carries identity and timestamps.
    before, body = src.split("priv fn fan(")
    packet = "@derive(Copy)\npriv struct Packet { part: u64, serial: u64, start: u64, offset: u64 }\n"
    body = body.replace("std.sync.Channel<u64>", "std.sync.Channel<Packet>")
    body = body.replace("std.sync.Channel.new<u64>", "std.sync.Channel.new<Packet>")
    for name in ("with_hints", "donor", "help_here", "helper", "listen_four"):
        line, = [line for line in body.splitlines() if " fn " + name in line]
        body = change(body, line, change(line, " needs { ", " needs { std.sys.Stdio, "))
    body = change(body, "Channel<Packet>) -> Step", "Channel<Packet>, serial: u64) -> Step")
    body = change(body, f"fan({ARGS}, part, count)", f"fan({ARGS}, part, count, serial)")
    body = change(body, "    start_watch(listener, options)\n    while true {", """    start_watch(listener, options)
    let serial: u64 = 0
    while true {
        serial += 1""")
    body = change(body, f"move watch, part, {ARGS})", f"move watch, part, {ARGS}, serial)")
    for i, name in enumerate("pqrs"):
        body = change(body, f"let {name} = fork {{ helper(a,", f"let {name} = fork {{ helper({i}, a,")
    for task, extra in (("help_here", "packet: Packet, "), ("helper", "")):
        fn = f"priv fn {task}<H: ?Discard + Handler + std.Shareable>("
        body = change(body, fn, fn + "worker: u64, " + extra)
    body = change(body, "let .Ok(part) = try hints.recv() else { return }",
                  "let .Ok(packet) = try hints.recv() else { return }\n        let part = packet.part")
    for name in "abcd":
        body = change(body, f"help_here({name},", f"help_here(worker, packet, {name},")
    body = change(body, "fn borrow_ready(listener: Acceptor) -> Option<Guest>",
                  "fn borrow_ready(listener: Acceptor) -> (Option<Guest>, u64)")
    body = change(body, "let (job, old) =", "let (job, left, old) =")
    body = change(body, "let saved = std.mem.replace(mut slot, .None)",
                  "let absent: u64 = 129\n        let saved = std.mem.replace(mut slot, .None)")
    body = change(body, "(Option<Guest>.None, Option<Watch>.None)", "(Option<Guest>.None, absent, Option<Watch>.None)")
    body = change(body, "(move found, move previous)", "(move found, left, move previous)")
    body = change(body, "let found = pop_due(mut watch)",
                  "let found = pop_due(mut watch)\n        let left = watch.due.len()")
    body = change(body, "    move job\n}", "    (move job, left)\n}")
    body = change(body, "for _ in 0..8 {", """let part = packet.part
    let serial = packet.serial
    let offset = packet.offset
    let sent = packet.start
    for attempt in 0..8 {""")
    visit = "        visit_guest(listener, options, app, control, budget, move guest)"
    body = change(body, """        let next = borrow_ready(listener)
        let .Some(guest) = move next else { return }
""" + visit, r"""        let (next, left) = borrow_ready(listener)
        let start = std.sys.Clock.now()
        let .Some(guest) = move next else {
            if attempt == 0 { std.sys.Stdio.write_out("miss $part $serial $offset $worker $sent $start $left\n") ?? () }
            return
        }
        let seat = guest.place
""" + visit + r"""
        let end = std.sys.Clock.now()
        std.sys.Stdio.write_out("visit $part $serial $offset $worker $sent $start $left $attempt $seat $end\n") ?? ()""")
    return before + packet + "priv fn fan(" + body


def build(binary, marked):
    original, host = floating.workers, floating.host

    def adapter(src):
        text = host(src)
        if marked:
            text = change(text, "group: view std.sync.Shared<wire.Directory>) needs { ",
                          "group: view std.sync.Shared<wire.Directory>) needs { std.sys.Stdio, ")
        return text

    with patch.object(floating, "workers", lambda src: workers(original(src), marked)), \
            patch.object(floating, "host", adapter):
        floating.build.build(binary.resolve(), guarded=True, floating=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    build(args.binary, args.marked)
