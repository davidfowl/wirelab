"""Use a bounded prefix of the watch's due stack for returning owners."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .build import change, prepare

HELPERS = """
// An empty seat or a claim without a drain is no reason to wait.
priv fn drain_end(listener: Acceptor, held: u64) -> u64 {
    let slot = held % 65536
    if slot == 0 || slot > listener.connections { return 0 }
    listener.room.table.with { table =>
        if table.ending || listener.claim.load(.SeqCst) != held { return 0 }
        if table.seats[slot - 1] is .Some(owner) && owner.closing { return owner.until }
        0
    }
}

// Return zero when no report should be held. Admissions to the same
// group can shorten its common cutoff but can never extend it.
priv fn group_end(now: u64, original: u64, existing: u64) -> u64 {
    let cap = if existing == 0 { now + 750000000 } else { existing }
    let end = if cap < original { cap } else { original }
    if end <= now { 0 } else { end }
}

priv fn join_group(listener: Acceptor, guest: Guest, existing: u64) -> u64 needs { std.sys.Clock, std.sys.Poll } {
    if guest.used == 0 || guest.head.len() != 0 || guest.upload is .Some(_) || !is_full(listener) { return 0 }
    let held = listener.claim.load(.SeqCst)
    if held == 0 { return 0 }
    let now = std.sys.Clock.now()
    if !claim_live(held, now) || now < guest.began + CROWD_INTERVAL_NS || !has_queued_peer(listener) { return 0 }
    if drain_end(listener, held) <= now { return 0 }
    group_end(now, guest.until, existing)
}

"""


def group(code):
    code = change(code, "    due: Vec<Guest>,", """    due: Vec<Guest>,
    held_returns: u64 = 0,
    release_one: bool = false,
    group_until: u64 = 0,""")
    code = change(code, "priv fn welcome(", HELPERS + "priv fn welcome(")
    code = change(code, "                if state.due.len() < most { state.due.push_linear(move guest) }",
                  """                let hold = if most != 0 && state.held_returns < 7 &&
                    state.due.len() == state.held_returns && !state.release_one && event.readable && !ended {
                    join_group(listener, guest, state.group_until)
                } else { 0 }
                if hold != 0 {
                    state.group_until = hold
                    state.held_returns += 1
                    state.due.push_linear(move guest)
                } else if state.due.len() - state.held_returns < most { state.due.push_linear(move guest) }""")
    code = change(code, "    let until = next", """    let until = next
    if state.held_returns != 0 && !state.release_one {
        let drain = drain_end(listener, listener.claim.load(.SeqCst))
        if !crowded || handed || control.is_stopping() || now >= drain || now >= state.group_until {
            // One turn for a ready listener to fill a vacancy before
            // the worker rechecks demand at reply time.
            state.release_one = true
            until = 0
        } else {
            if drain < until { until = drain }
            if state.group_until < until { until = state.group_until }
        }
    }""")
    return change(code, "priv fn pop_due(", """// Never gate abandonment. Each worker checks the cutoff before
// looking for a different queued job, even on a busy watch.
priv fn pop_ready(mut state: Watch) -> Option<Guest> needs { std.sys.Clock } {
    if state.held_returns != 0 && state.due.len() == state.held_returns {
        if !state.release_one && std.sys.Clock.now() < state.group_until { return .None }
        state.held_returns -= 1
        state.release_one = false
        if state.held_returns == 0 { state.group_until = 0 }
    }
    pop_due(mut state)
}

priv fn pop_due(""")


def acknowledged(code):
    # Keep the group and its cutoff. Only change the decision to
    # dispatch again while the last released slot is still off-table.
    code = change(code, "    release_one: bool = false,", """    release_one: bool = false,
    publishing: u64 = 0,
    publish_until: u64 = 0,""")
    code = change(code, "        state.held_returns -= 1", """        if state.held_returns > 1 {
            state.publishing = state.due[state.held_returns - 1].place
            state.publish_until = std.sys.Clock.now() + 10000000
        } else { state.publish_until = 0 }
        state.held_returns -= 1""")
    code = change(code, """        let drain = drain_end(listener, listener.claim.load(.SeqCst))
        if !crowded || handed || control.is_stopping() || now >= drain || now >= state.group_until {""",
        """        let pending = now < state.publish_until && listener.room.table.with { table =>
            table.seats[state.publishing] is .None
        }
        let drain = drain_end(listener, listener.claim.load(.SeqCst))
        if !crowded || handed || control.is_stopping() || now >= state.group_until || (!pending && now >= drain) {""")
    return change(code, "            if drain < until { until = drain }",
        """            let revisit = if pending { state.publish_until } else { drain }
            if revisit < until { until = revisit }""")


def build(folder, ack=False):
    binary = folder / ("ack" if ack else "group") / "blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        room = root / "src/blood/room.blood"
        shutdown = root / "src/blood/shutdown.blood"
        code = group(room.read_text())
        room.write_text(acknowledged(code) if ack else code)
        shutdown.write_text(change(shutdown.read_text(), "match (pop_due(mut state))",
                                   "match (pop_ready(mut state))"))
        for p in (room, shutdown):
            print(p.name, sha256(p.read_bytes()).hexdigest(), flush=True)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(binary.parent.name, sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("group", "ack"):
        sys.exit("choose group or ack")
    build(Path(sys.argv[1]).resolve(), sys.argv[2] == "ack")
