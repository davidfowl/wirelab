"""Reserve four entries per donor within a common sixteen-entry queue."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import shared_guest
from ..switch_build import change


def reserve(src, marked=False):
    before, body = src.split("priv linear struct Transfer { ")
    body = """
priv struct Credits {
    a: std.sync.Semaphore = std.sync.Semaphore.new(4),
    b: std.sync.Semaphore = std.sync.Semaphore.new(4),
    c: std.sync.Semaphore = std.sync.Semaphore.new(4),
    d: std.sync.Semaphore = std.sync.Semaphore.new(4),
}

priv fn reserve_entry(credit: Credits, part: u64) -> bool {
    if part == 0 { credit.a.try_acquire(1) }
    else if part == 1 { credit.b.try_acquire(1) }
    else if part == 2 { credit.c.try_acquire(1) }
    else { credit.d.try_acquire(1) }
}

priv fn release_entry(credit: Credits, part: u64) {
    if part == 0 { credit.a.release(1) }
    else if part == 1 { credit.b.release(1) }
    else if part == 2 { credit.c.release(1) }
    else { credit.d.release(1) }
}

priv linear struct Transfer { """ + body
    body = change(body, "let hints = std.sync.Channel.new<Transfer>(4)",
                  "let credit = Credits {}\n        let hints = std.sync.Channel.new<Transfer>(16)")
    body = body.replace("hints: std.sync.Channel<Transfer>", "credit: Credits, hints: std.sync.Channel<Transfer>")
    body = body.replace(", hints)", ", credit, hints)").replace(", hints, serial)", ", credit, hints, serial)")
    body = change(body, "fan(mut state, hints,", "fan(mut state, credit, hints,")
    for name in ("discard_transfer", "restore_guest"):
        body = body.replace(f"{name}(", f"{name}(credit, ")
        body = change(body, f"fn {name}(credit,", f"fn {name}(credit: Credits,")
    at = "        let job = Transfer { part,"
    report = r'''            std.sys.Stdio.write_out("quota $part $serial $limit $offset $sent 0 $seat\n") ?? ()
''' if marked else ""
    body = change(body, at, """        if !reserve_entry(credit, part) {
""" + report + """            state.due.push_linear(move guest)
            return
        }
        let job = Transfer { part,""")
    # All three places that unpack a transfer return its permit, including
    # the drain after helper join. A send failure still owns the transfer.
    unpack = [line for line in body.splitlines() if "let Transfer {" in line]
    if len(unpack) != 3 or any(" = move item" not in line for line in unpack):
        raise ValueError("unexpected transfer consumers")
    body = body.replace("    let Transfer { guest, .. } = move item",
                        "    let Transfer { part, guest, .. } = move item\n    release_entry(credit, part)")
    receiver, = (line for line in unpack if "part" in line)
    body = change(body, receiver, receiver + "\n        release_entry(credit, part)")
    return before + body


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    base = shared_guest.workers
    with patch.object(shared_guest, "workers", lambda src, marked: reserve(base(src, marked), marked)):
        shared_guest.build(args.binary, args.marked)
