"""Pop up to two ready guests per lock on an otherwise unchanged floating watch."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating
from ..switch_build import change


def workers(src):
    before, body = src.split("priv fn borrow_ready(")
    take, rest = body.split("priv fn help_here<")
    take = change(take, "-> Option<Guest>", "-> (Option<Guest>, Option<Guest>)")
    take = change(take, "(job, old)", "(job, extra, old)")
    take = change(take, "(Option<Guest>.None, Option<Watch>.None)",
                  "(Option<Guest>.None, Option<Guest>.None, Option<Watch>.None)")
    take = change(take, "let found = pop_due(mut watch)",
                  "let found = pop_due(mut watch)\n        let second = pop_due(mut watch)")
    take = change(take, "(move found, move previous)", "(move found, move second, move previous)")
    take = change(take, "    move job\n}", "    (move job, move extra)\n}")
    rest = change(rest, """    for _ in 0..8 {
        if std.tasks.scope_cancelled() { return }
        let next = borrow_ready(listener)
        let .Some(guest) = move next else { return }
        visit_guest(listener, options, app, control, budget, move guest)
    }""", """    for _ in 0..4 {
        if std.tasks.scope_cancelled() { return }
        let (first, second) = borrow_ready(listener)
        if move first is .Some(one) { visit_guest(listener, options, app, control, budget, move one) }
        let .Some(two) = move second else { return }
        visit_guest(listener, options, app, control, budget, move two)
    }""")
    return before + "priv fn borrow_ready(" + take + "priv fn help_here<" + rest


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    args = p.parse_args()
    generate = floating.workers
    with patch.object(floating, "workers", lambda src: workers(generate(src))):
        floating.build.build(args.binary.resolve(), guarded=True, floating=True)
