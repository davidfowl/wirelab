"""Hand off a linear guest before exposing the rest of the batch."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import fanout
from ..switch_build import change


def workers(text, marked=False):
    kind = "Packet" if marked else "u64"
    before, rest = text.split("priv fn fan(")
    fan, rest = rest.split("priv fn with_hints(")
    before += f"priv linear struct Transfer {{ tag: {kind}, guest: Guest }}\n"
    before += """
priv fn restore_guest(mut state: Watch, move item: Transfer) {
    let Transfer { guest, .. } = move item
    state.due.push_linear(move guest)
}

priv fn discard_transfer(move item: Transfer) needs { std.sys.Net } {
    let Transfer { guest, .. } = move item
    drop_guest(move guest)
}

"""
    fan = change(fan, "h0: ", "mut state: Watch, h0: ")
    for i in range(4):
        tag = "packet" if marked else "part"
        old = (f"let sent: u64 = if (h{i}.try_send(packet)) is .Err(_) {{ 0 }} else {{ 1 }}"
               if marked else f"let _ = h{i}.try_send(part)")
        give = """let .Some(guest) = pop_due(mut state) else { return }
        """
        if marked:
            give += "let seat = guest.place\n        let sent: u64 = 1\n        "
        give += f"""let job = Transfer {{ tag: {tag}, guest: move guest }}
        match move h{i}.try_send(move job) {{
            .Ok(_) => {{}},"""
        for reason in ("Full", "Closed"):
            refused = "sent = 0; " if marked else ""
            give += f"""
            .Err(.{reason} {{ item }}) => {{ {refused}restore_guest(mut state, move item) }},"""
        fan = change(fan, old, give + "\n        }")
        if marked:
            fan = change(fan, f"{i} $start $sent", f"{i} $start $sent $seat")
    watch, service = rest.split("priv fn offers(")
    call, = (line for line in watch.splitlines() if "fan(" in line)
    publish = "                set_aside(listener, move state, std.sys.Clock.now())"
    watch = change(watch, publish + "\n" + call,
                   call.replace("fan(", "fan(mut state, ") + "\n" + publish)
    for i in range(4):
        service = change(service, f"move box{i}) {{ move _item => () }}",
                         f"move box{i}) {{ move item => discard_transfer(move item) }}")
    service = change(service, "let .Ok(" + ("packet" if marked else "part") + ") = try hints.recv() else { return }",
                     "let .Ok(item) = try hints.recv() else { return }\n        let Transfer { tag, guest } = move item")
    if marked:
        service = change(service, "        let part = packet.part", "        let packet = tag\n        let part = packet.part")
    else:
        service = change(service, "        if part == 0", "        let part = tag\n        if part == 0")
    for room in "abcd":
        args = "worker, packet, " if marked else ""
        service = change(service, f"help_here({args}{room},", f"help_here(move guest, {args}{room},")
    signature = "priv fn help_here<H: ?Discard + Handler + std.Shareable>("
    service = change(service, signature, signature + "move first: Guest, ")
    serve = "visit_guest(listener, options, app, control, budget, move first)"
    if marked:
        service = change(service, "    for attempt in 0..8 {", r"""    let first_seat = first.place
    let began = std.sys.Clock.now()
    """ + serve + r"""
    let ended = std.sys.Clock.now()
    std.sys.Stdio.write_out("direct $part $serial $offset $worker $sent $began $first_seat $ended\n") ?? ()
    for attempt in 1..8 {""")
        line, = (line for line in service.splitlines() if "if attempt == 0" in line)
        service = change(service, line + "\n", "")
    else:
        service = change(service, "    for _ in 0..8 {", "    " + serve + "\n    for _ in 1..8 {")
    body = "priv fn fan(" + fan + "priv fn with_hints(" + watch + "priv fn offers(" + service
    body = body.replace(f"Channel<{kind}>", "Channel<Transfer>")
    return before + body.replace(f"Channel.new<{kind}>", "Channel.new<Transfer>")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    hints = fanout.workers
    with patch.object(fanout, "workers", lambda src, marked: workers(hints(src, marked), marked)):
        fanout.build(args.binary, args.marked)
