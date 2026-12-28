"""Pop one quick local guest without making the rest invisible to helpers."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import receipts, relay_route
from ..switch_build import change


LOCAL = """
priv enum LocalWork {
    GuestReady { guest: Guest },
    Own { watch: Watch },
    Away,
}

priv fn quick_local(cost: u64, pending: u64, ready: u64) -> bool {
    cost <= QUICK_NS && pending == 0 && ready > 0
}

priv fn local_work(listener: Acceptor) -> LocalWork needs { std.sys.Clock, std.sys.Net } {
    let (work, old, wake) = listener.room.aside.with { slot =>
        let saved = std.mem.replace(mut slot, .None)
        let .Some(watch) = move saved else {
            listener.room.since.store(0, .SeqCst)
            return (LocalWork.Away, Option<Watch>.None, false)
        }
        if quick_local(listener.room.cost.load(.Relaxed), watch.offers, watch.due.len()) {
            if pop_due(mut watch) is .Some(guest) {
                let previous = std.mem.replace(mut slot, .Some(move watch))
                let now = std.sys.Clock.now()
                listener.room.since.store(now, .SeqCst)
                return (LocalWork.GuestReady(move guest), move previous, now != 0)
            }
        }
        listener.room.since.store(0, .SeqCst)
        (LocalWork.Own(move watch), Option<Watch>.None, false)
    }
    if move old is .Some(other) { drop_watch(move other) }
    if wake && listener.room.asleep.swap(false, .SeqCst) { listener.room.dog.with { w => if w is .Some(handle) { handle.wake() } } }
    move work
}
"""


def local(src):
    before, donor = src.split("priv fn donor<")
    donor = change(donor, """match (take_up(listener)) {
            .Some(watch) => with_hints""", """match (local_work(listener)) {
            .GuestReady(ready) => Step.Serve(move ready),
            .Own(watch) => with_hints""")
    donor = change(donor, ".None => without_watch(listener)", ".Away => without_watch(listener)")
    return before + LOCAL + "\npriv fn donor<" + donor


def build(binary, marked):
    original = relay_route.route
    with patch.object(relay_route, "route", lambda src: local(original(src))):
        if marked:
            receipts.build(binary)
        else:
            relay_route.build(binary, marked=False)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--marked", action="store_true")
    args = parser.parse_args()
    build(args.binary, args.marked)
