"""One held return on top of the independent-confirmation listener from §649."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_clock.build import change, prepare

HELPERS = """
// Only an existing owner with a first readable report, never an
// upload, a new arrival or a partially read head. No input consumed.
priv fn dispatch_until(listener: Acceptor, guest: Guest, held: u64) -> u64 needs { std.sys.Clock, std.sys.Poll } {
    if guest.used == 0 || guest.head.len() != 0 || guest.upload is .Some(_) || !is_full(listener) { return 0 }
    let now = std.sys.Clock.now()
    if !claim_live(held, now) || now < guest.began + CROWD_INTERVAL_NS || !has_queued_peer(listener) { return 0 }
    let slot = held % 65536
    if slot == 0 || slot > listener.connections { return 0 }
    let end = listener.room.table.with { table =>
        if table.ending || listener.claim.load(.SeqCst) != held { return 0 }
        if table.seats[slot - 1] is .Some(owner) && owner.closing { return owner.until }
        0
    }
    dispatch_limit(now, guest.until, end)
}

priv fn dispatch_limit(now: u64, original: u64, drain: u64) -> u64 {
    let end = if original < drain { original } else { drain }
    if end <= now { return 0 }
    if end - now > CROWD_INTERVAL_NS { now + CROWD_INTERVAL_NS } else { end }
}

"""


def dispatch(code):
    code = change(code, "    due: Vec<Guest>,", """    due: Vec<Guest>,
    // Only the bottom of the existing due stack may wait. The watch
    // owns it across handoff and already returns it on shutdown.
    dispatch_at: u64 = 0,
    dispatch_claim: u64 = 0,""")
    code = change(code, "priv fn welcome(", HELPERS + "priv fn welcome(")
    code = change(code, "                if state.due.len() < most { state.due.push_linear(move guest) }",
                  """                if state.due.len() < most {
                    if state.due.len() == 0 && event.readable && !ended {
                        state.dispatch_claim = listener.claim.load(.SeqCst)
                        if state.dispatch_claim != 0 {
                            state.dispatch_at = dispatch_until(listener, guest, state.dispatch_claim)
                        }
                    }
                    state.due.push_linear(move guest)
                }""")
    code = change(code, "    let until = next", """    let until = next
    if state.dispatch_at != 0 {
        if now >= state.dispatch_at || handed || control.is_stopping() || !crowded ||
            listener.claim.load(.SeqCst) != state.dispatch_claim {
            // Give accept_clients its usual chance to refill before
            // the next pop. A changed claim cannot extend the wait.
            state.dispatch_at = 0
            until = 0
        } else if state.dispatch_at < until { until = state.dispatch_at }
    }""")
    return change(code, "    match (try state.due.pop()) {", """    if state.due.len() == 1 && state.dispatch_at != 0 { return .None }
    match (try state.due.pop()) {""")


def build(folder, candidate):
    binary = folder / ("dispatch" if candidate else "rearm") / "blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        room = root / "src/blood/room.blood"
        if candidate:
            room.write_text(dispatch(room.read_text()))
        print("room", sha256(room.read_bytes()).hexdigest(), flush=True)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(binary.parent.name, sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    for candidate in (False, True):
        build(Path(sys.argv[1]).resolve(), candidate)
