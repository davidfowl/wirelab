"""Ask for more help only after a helper finds work in the same room."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating
from ..switch_build import change


RULES = """
@derive(Copy)
priv struct RelayHint { part: u64, budget: u64 }

priv fn relay_budget(budget: u64, remaining: u64) -> u64 {
    if budget <= 1 { return 0 }
    let available = remaining / 8
    if available < budget - 1 { available } else { budget - 1 }
}

priv fn offer_relay(hints: std.sync.Channel<RelayHint>, part: u64, count: u64) {
    if count > 0 {
        let _ = hints.try_send(RelayHint { part, budget: count })
    }
}
"""


def workers(src):
    before, rest = src.split("priv fn with_hints(")
    rest = rest.replace("std.sync.Channel<u64>", "std.sync.Channel<RelayHint>")
    rest = change(rest, "std.sync.Channel.new<u64>(4)", "std.sync.Channel.new<RelayHint>(4)")
    rest = change(rest, """                for _ in 0..count {
                    if (hints.try_send(part)) is .Err(_) { break }
                }""", "                offer_relay(hints, part, count)")
    rest = change(rest, "fn borrow_ready(listener: Acceptor) -> Option<Guest>",
                  "fn borrow_ready(listener: Acceptor) -> (Option<Guest>, u64)")
    rest = change(rest, "let (job, old) =", "let (job, left, old) =")
    rest = change(rest, "let saved = std.mem.replace(mut slot, .None)",
                  "let empty: u64 = 0\n        let saved = std.mem.replace(mut slot, .None)")
    rest = change(rest, "(Option<Guest>.None, Option<Watch>.None)",
                  "(Option<Guest>.None, empty, Option<Watch>.None)")
    rest = change(rest, "let found = pop_due(mut watch)",
                  "let found = pop_due(mut watch)\n        let left = watch.due.len()")
    rest = change(rest, "(move found, move previous)", "(move found, left, move previous)")
    rest = change(rest, "    move job\n}", "    (move job, left)\n}")
    rest = change(rest, "priv fn help_here<H: ?Discard + Handler + std.Shareable>(",
                  "priv fn help_here<H: ?Discard + Handler + std.Shareable>(hint: RelayHint, hints: std.sync.Channel<RelayHint>, ")
    rest = change(rest, "for _ in 0..8 {", "for attempt in 0..8 {")
    rest = change(rest, """        let next = borrow_ready(listener)
        let .Some(guest) = move next else { return }""", """        let (next, left) = borrow_ready(listener)
        let .Some(guest) = move next else { return }
        if attempt == 0 { offer_relay(hints, hint.part, relay_budget(hint.budget, left)) }""")
    rest = change(rest, "let .Ok(part) = try hints.recv() else { return }",
                  "let .Ok(hint) = try hints.recv() else { return }\n        let part = hint.part")
    for name in "abcd":
        rest = change(rest, f"help_here({name},", f"help_here(hint, hints, {name},")
    return before + RULES + "\npriv fn with_hints(" + rest


def compile_host(out):
    original = floating.workers
    with patch.object(floating, "workers", lambda src: workers(original(src))):
        floating.build.build(out.resolve(), guarded=True, floating=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    compile_host(parser.parse_args().out)
