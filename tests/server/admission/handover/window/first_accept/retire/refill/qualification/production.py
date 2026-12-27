"""Remove the private experiment selector before checking the entire Blood workspace."""
from hashlib import sha256
from pathlib import Path
import sys

from ..build import ROOT, combined, function, probe

ORIGINAL = "155806d0a226e58bfaf8a4cb797259a54443274e1f40d4310eda55fe0164b246"
CANDIDATE = "4d0ecac7408bc17997f4f3e6519ef6de103ac70317885fb9c9f21f3b591d29c2"


def watcher(original):
    if sha256(original.encode()).hexdigest() != ORIGINAL:
        raise ValueError("different initial watcher")
    source = combined(original)
    change = probe.change
    source = change(source, "protected_wait(since, moved, now, 2)", "protected_wait(since, moved, now)")
    source = change(source, function(source, "protected_wait"), """// An idle peer may be about to reuse its connection when a reply
// makes room. Wait through one long client pause after that handover,
// without skipping ahead to a younger peer. A subsequent move can
// renew the wait. The watch clock may predate the snapshot of moved.
priv fn protected_wait(since: u64, moved: u64, now: u64) -> bool {
    if moved == 0 || moved < since { return false }
    now - since < 600000000 || now < moved || now - moved < 400000000
}""")
    guard = "    if CROWD_INTERVAL_NS <= GRACE_NS { return finished + CROWD_INTERVAL_NS }"
    source = change(source, guard, "    // A shorter configured interval must never underflow the delay.\n" + guard)
    if sha256(source.encode()).hexdigest() != CANDIDATE:
        raise ValueError("different generated watcher")
    return source


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve() / "src/blood/room.blood"
    if path == ROOT / "src/blood/room.blood":
        raise ValueError("use a disposable copy")
    path.write_text(watcher(path.read_text()))
    print(sha256(path.read_bytes()).hexdigest())
