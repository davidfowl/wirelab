"""Offer four ordered linear guests per helper while the donor owns the watch."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import direct_guest, fanout
from ..switch_build import change

NAMES = ("first", "second", "third", "fourth")
FIELDS = ", ".join(f"{name}: Guest" for name in NAMES)
MOVED = ", ".join("move " + name for name in NAMES)


def restore(names):
    return "\n".join("    state.due.push_linear(move " + name + ")" for name in reversed(names))


def take(tag):
    out = [f"priv fn take_four(mut state: Watch, tag: {tag}) -> Option<Transfer> {{"]
    for i, name in enumerate(NAMES):
        out.append(f"    let .Some({name}) = pop_due(mut state) else {{")
        if i:
            out.extend("    " + line for line in restore(NAMES[:i]).splitlines())
        out.append("        return .None\n    }")
    fields = ", ".join(f"{name}: move {name}" for name in NAMES)
    out.append("    .Some(Transfer { tag, " + fields + " })\n}\n")
    return "\n".join(out)


def workers(src, marked=False):
    text = direct_guest.workers(src, marked)
    tag = "Packet" if marked else "u64"
    text = change(text, f"tag: {tag}, guest: Guest", f"tag: {tag}, {FIELDS}")
    before, rest = text.split("priv fn restore_guest(")
    _, rest = rest.split("priv fn fan(")
    before += take(tag) + """
priv fn restore_guest(mut state: Watch, move item: Transfer) {
    let Transfer { first, second, third, fourth, .. } = move item
""" + restore(NAMES) + """
}

priv fn discard_transfer(move item: Transfer) needs { std.sys.Net } {
    let Transfer { first, second, third, fourth, .. } = move item
""" + "\n".join(f"    drop_guest(move {name})" for name in NAMES) + """
}

"""
    fan, service = rest.split("priv fn with_hints(")
    arg = "packet" if marked else "part"
    start = "        let .Some(guest) = pop_due(mut state) else { return }\n"
    end = f"        let job = Transfer {{ tag: {arg}, guest: move guest }}"
    setup = f"        let .Some(job) = take_four(mut state, {arg}) else {{ return }}"
    if marked:
        start += "        let seat = guest.place\n        let sent: u64 = 1\n"
        setup += "\n        let sent: u64 = 1"
        setup += "".join(f"\n        let seat{i} = job.{name}.place" for i, name in enumerate(NAMES))
        fan = fan.replace("$sent $seat", "$sent $seat0 $seat1 $seat2 $seat3")
    if fan.count(start + end) != 4:
        raise ValueError("expected four send sites")
    fan = fan.replace(start + end, setup)
    service = change(service, "let Transfer { tag, guest }", "let Transfer { tag, first, second, third, fourth }")
    service = service.replace("help_here(move guest,", f"help_here({MOVED},")
    service = change(service, "(move first: Guest,", "(" + ", ".join(f"move {n}: Guest" for n in NAMES) + ",")
    visit = "    visit_guest(listener, options, app, control, budget, move first)"
    if marked:
        visit = ("    let first_seat = first.place\n    let began = std.sys.Clock.now()\n" + visit +
                 r"""
    let ended = std.sys.Clock.now()
    std.sys.Stdio.write_out("direct $part $serial $offset $worker $sent $began $first_seat $ended\n") ?? ()""")
    visits = [visit.replace("first", name).replace("$began $", f"$began {i} $")
              .replace("began", f"began{i}").replace("ended", f"ended{i}") for i, name in enumerate(NAMES)]
    service = change(service, visit, "\n".join(visits))
    service = change(service, " in 1..8 {", " in 4..8 {")
    return before + "priv fn fan(" + fan + "priv fn with_hints(" + service


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--marked", action="store_true")
    args = p.parse_args()
    hints = fanout.workers
    with patch.object(fanout, "workers", lambda src, marked: workers(hints(src, marked), marked)):
        fanout.build(args.binary, args.marked)
