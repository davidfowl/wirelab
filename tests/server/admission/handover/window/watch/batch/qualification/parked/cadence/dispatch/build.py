"""Reserve one waiting worker for an already readable, inline replacement."""
from hashlib import sha256
from pathlib import Path

from tests.server.admission.handover.window import preimage
from ..build import ROOT, candidate, patch, pins, probe

HELPERS = """
// free counts waiters less queued jobs. One attempt, never spin.
priv fn offer_inline(listener: Acceptor, peer: std.os.Fd) -> bool needs { std.sys.Poll } {
    let free = listener.room.free.load(.SeqCst)
    if free <= 0 || !(sample(peer) ?? false) { return false }
    let (_, won) = listener.room.free.compare_exchange(free, free - 1, .SeqCst, .SeqCst)
    won
}

// A failed offer still belongs to this watch. Cancel the reservation
// and restore the guest for the ordinary poll or shutdown path.
priv fn return_inline(listener: Acceptor, move item: Job) needs { std.sys.Net } {
    let _ = listener.room.free.fetch_add(1, .SeqCst)
    if move item is .Serve(guest) {
        listener.room.table.with { table => sit(mut table, move guest) }
    }
}
"""


def dispatch(source):
    change = probe.change
    source = change(source, """        let watched = try watch(mut state.poll, peer, place)
        let guest = Guest {""", """        let watched = try watch(mut state.poll, peer, place)
        let direct = count == 1 && watched is .Ok(_) && offer_inline(listener, peer)
        let guest = Guest {""")
    return change(source, """        listener.room.table.with { table =>
            table.news[place] = false
            table.space[place] = false
            if watched is .Err(_)""", """        if direct {
            listener.room.table.with { table =>
                table.news[place] = false
                table.space[place] = false
            }
            // offer_inline has already charged this job.
            match (listener.room.ready.try_send(.Serve(move guest))) {
                .Ok(_) => {},
                .Err(.Full { item }) => return_inline(listener, move item),
                .Err(.Closed { item }) => return_inline(listener, move item),
            }
            continue
        }
        listener.room.table.with { table =>
            table.news[place] = false
            table.space[place] = false
            if watched is .Err(_)""") + HELPERS


def materialize(work, single=False, ordinary=False):
    preimage.prepare(work)
    path = work / "src/blood/room.blood"
    source = path.read_text()
    expected = pins(source)
    if sha256(source.encode()).hexdigest() != expected.source:
        raise ValueError("different listener")
    guarded = candidate(patch(source, wide=True))
    if sha256(guarded.encode()).hexdigest() != expected.guarded:
        raise ValueError("different guarded watcher")
    direct = dispatch(guarded)
    if sha256(direct.encode()).hexdigest() != expected.dispatch:
        raise ValueError("different dispatch watcher")
    path.write_text(guarded if ordinary else direct)
    if single:
        app = work / probe.HELLO / "main.blood"
        app.write_text(probe.change(app.read_text(), "let options = wire.ServerOptions {}",
                                    "let options = wire.ServerOptions { workers: 1 }"))
    print("watcher", sha256(path.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--single", action="store_true")
    parser.add_argument("--ordinary", action="store_true")
    args = parser.parse_args()
    work = args.dest.resolve()
    materialize(work, args.single, args.ordinary)
    binary = probe.compile_example(work)
    print("binary", sha256(binary.read_bytes()).hexdigest())
