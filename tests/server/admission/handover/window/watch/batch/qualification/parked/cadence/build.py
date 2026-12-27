"""Change only the next scheduled observation in a disposable refill build."""
import argparse
from hashlib import sha256
from pathlib import Path

from ....build import ROOT, patch, probe

ORIGINAL = "0eaca9e9a981e6951744f4f8e7c07dcb90c50ab6d92db63c71dc97b90d1545a4"
RESCHEDULE = """
// Only after every attempted retirement has actually refilled a place.
// Keep two positive scans, one grace apart, with at least a whole
// interval between successful turns. A later poll still rechecks demand.
priv fn following_scan(finished: u64) -> u64 {
    finished + (CROWD_INTERVAL_NS - GRACE_NS)
}
"""


def candidate(source, *, measured=False):
    if sha256(source.encode()).hexdigest() != ORIGINAL:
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
