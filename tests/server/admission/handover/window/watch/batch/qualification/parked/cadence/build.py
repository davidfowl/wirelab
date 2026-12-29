"""Change only the next scheduled observation in a disposable refill build."""
import argparse
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

from ....build import ROOT, patch, probe


class Watcher(NamedTuple):
    source: str
    refill: str
    measured: str
    guarded: str
    dispatch: str


# The archived observations predate #297. Require exact matches all
# the way from the listener to the generated watcher on either source.
RECORDED = Watcher(
    "832911d3ab5565894e20993b22c8f02f9cdca405159954c7ef39274c22aa971f",
    "0eaca9e9a981e6951744f4f8e7c07dcb90c50ab6d92db63c71dc97b90d1545a4",
    "8ce326f6921d14e5a58659665eb93587a6a4c78204994853e9b2b8c16dae2277",
    "cc6ee3db1273ca16dc13cdafd2ea88f51c42127ef88059f8eef6665dadc8212e",
    "eb81db33dccdb3bac6097ea394b6d1b63e44e8805ebf58275d2c8fc953e9e3a2",
)
STAY = Watcher(
    "155806d0a226e58bfaf8a4cb797259a54443274e1f40d4310eda55fe0164b246",
    "633bb71e057b5b44d457772c48c5fb3389268c00065020dbd0053539a7e1904f",
    "16aecaf24b3cdebd30f1c4addd34a5d56de2d844e63b3cdc5574dec2cbc72aa6",
    "0c8d8e1a07cd1728b576d95a60355c9ae80b7cd81e046c97cc605a99f98ea136",
    "25e9ce495ed21cd00906a3e0c648caa96e5c28bef9c7c1786a2328804682a87f",
)

# After #396, which counts waiting replies again under the room lock.
RECOUNT = Watcher(
    "fa2165c420e7fbacb3a3f94f0bde4dfa4be1202adfbee317a14a404289f8a2bf",
    "d475578ae19741387dd0ccc7ce0633aaba4212f7d54a9e084077c0aba144b11f",
    "7cb22cfa65ecd9fd728c876972dc8ca8893e5538f9b7410229bd66999257fd0b",
    "38e800bcc252aafc59d54a0953514e68d448d5798eb76604aab1e247c9975597",
    "31db90bb9ad021312bd0a7fed72abfd0902049e01c86b50ff05fda9225a85015",
)


def pins(source):
    if "held: std.sync.Atomic<u64>) -> Option<Guest>" in source:
        return RECOUNT
    return STAY if "priv fn gather_strays(" in source else RECORDED


RESCHEDULE = """
// Only after every attempted retirement has actually refilled a place.
// Keep two positive scans, one grace apart, with at least a whole
// interval between successful turns. A later poll still rechecks demand.
priv fn following_scan(finished: u64) -> u64 {
    finished + (CROWD_INTERVAL_NS - GRACE_NS)
}
"""


def candidate(source, *, measured=False):
    if sha256(source.encode()).hexdigest() != pins(source).refill:
        raise ValueError("expected the previous trial source")
    source = probe.change(source, "    for _ in 0..share {", """    let filled: u64 = 0
    for _ in 0..share {""")
    source = probe.change(source, """        accept_some(listener, options, mut state, 1)
        if !is_full(listener) { return }
    }
}""", """        accept_some(listener, options, mut state, 1)
        if !is_full(listener) { return }
        filled += 1
    }
    if filled == 0 || filled != share || control.retire.is_set() || control.is_stopping() { return }
    if listener.moved.load(.SeqCst) != moved || claim_live(listener.claim.load(.SeqCst), std.sys.Clock.now()) { return }
    if is_full(listener) && has_queued_peer(listener) {
        state.crowd = following_scan(std.sys.Clock.now())
    }
}""") + RESCHEDULE

    if measured:
        return source
    # With the existing 10 ms altered poll, keep the original scheduling
    # rule instead of subtracting a 50 ms grace from a smaller u64.
    return probe.change(source, "    finished + (CROWD_INTERVAL_NS - GRACE_NS)", """    if CROWD_INTERVAL_NS <= GRACE_NS { return finished + CROWD_INTERVAL_NS }
    finished + (CROWD_INTERVAL_NS - GRACE_NS)""")


def build(dest, measured):
    probe.prepare(dest, ROOT)
    path = dest / "src/blood/room.blood"
    path.write_text(candidate(patch(path.read_text(), wide=True), measured=measured))
    print("watcher", sha256(path.read_bytes()).hexdigest(), flush=True)
    binary = probe.compile_example(dest)
    print("server", sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--measured", action="store_true", help="reconstruct the first trial with fixed constants")
    args = parser.parse_args()
    build(args.dest.resolve(), args.measured)
