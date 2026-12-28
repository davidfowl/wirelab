"""Revalidate a watchdog observation while holding the aside mutex."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating, local_pop, receipts
from ..switch_build import change


CLAIM = """
priv fn guard_take(listener: Acceptor, observed: u64) -> Option<Watch> {
    listener.room.aside.with { slot =>
        if observed == 0 { return Option<Watch>.None }
        let (_, current) = listener.room.since.compare_exchange(observed, 0, .SeqCst, .SeqCst)
        if !current { return Option<Watch>.None }
        std.mem.replace(mut slot, .None)
    }
}
"""
CHECK = """        if observed == 0 { return Option<Watch>.None }
        let (_, current) = listener.room.since.compare_exchange(observed, 0, .SeqCst, .SeqCst)
        if !current { return Option<Watch>.None }"""


def room(src, prior, marked):
    claim = CLAIM
    if prior:
        if not marked:
            raise ValueError("use local_pop for the unmarked control")
        claim = change(claim, CHECK, "        listener.room.since.store(0, .SeqCst)")
    if marked:
        src = change(src, "    since: std.sync.Atomic<u64>,",
                     "    since: std.sync.Atomic<u64>,\n    transfer: std.sync.Atomic<u64>,")
        src = change(src, "since: std.sync.Atomic.new<u64>(0),",
                     "since: std.sync.Atomic.new<u64>(0), transfer: std.sync.Atomic.new<u64>(129),")
        # Last transfer recorded only for an occupied slot. The helper
        # reads it only on an absent watch under this same mutex.
        src = change(src, "        std.mem.swap(mut w, mut holder)",
                     "        std.mem.swap(mut w, mut holder)\n        listener.room.transfer.store(129, .SeqCst)")
        prefix, take = src.split("priv fn take_up(")
        take = change(take, "        std.mem.replace(mut w, .None)\n    }\n}",
                      """        if w is .Some(_) { listener.room.transfer.store(130, .SeqCst) }
        std.mem.replace(mut w, .None)
    }
}""")
        src = prefix + "priv fn take_up(" + take
        claim = change(claim, "    listener.room.aside.with { slot =>", """    listener.room.aside.with { slot =>
        let same = listener.room.since.load(.SeqCst) == observed""")
        claim = change(claim, "        std.mem.replace(mut slot, .None)", """        if slot is .Some(_) {
            listener.room.transfer.store(if same { 131 } else { 132 }, .SeqCst)
        }
        std.mem.replace(mut slot, .None)""")
    return change(src, "else if take_up(listener) is .Some(watch) { offered",
                  "else if guard_take(listener, since) is .Some(watch) { offered") + claim


def tag(src):
    src = change(src, "        (LocalWork.Own(move watch)", """        listener.room.transfer.store(133 + watch.due.len(), .SeqCst)
        (LocalWork.Own(move watch)""")
    return change(src, "let empty: u64 = 129", "let empty = listener.room.transfer.load(.SeqCst)")


def build(binary, prior, marked):
    original, instrument = floating.room, receipts.instrument
    with patch.object(floating, "room", lambda src: room(original(src), prior, marked)), \
            patch.object(receipts, "instrument", lambda src: tag(instrument(src))):
        local_pop.build(binary, marked)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    parser.add_argument("--prior", action="store_true")
    args = parser.parse_args()
    build(args.binary, args.prior, args.marked)
