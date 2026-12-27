"""Protect publication of the first owner before the first protected pop."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_events.build import change, configure, delay, prepare

LEAD = "fence_lead"
ARMS = ("fence_start", "fence_lead_start", "fence_lead", "fence_lead_trace",
        "fence_pause", "fence_lead_pause")

WINDOW = """priv fn lead_end(now: u64, original: u64) -> u64 {
    if original <= now { return 0 }
    if original - now > CROWD_INTERVAL_NS { now + CROWD_INTERVAL_NS } else { original }
}

"""
MARK = """                if ordinary && guest.used != 0 && guest.head.len() == 0 &&
                    guest.upload is .None && is_full(listener) {
                    let now = std.sys.Clock.now()
                    if now >= guest.began + CROWD_INTERVAL_NS && has_queued_peer(listener) {
                        state.publishing = guest.place
                        state.publish_until = lead_end(now, guest.until)
TRACE
                    }
                }
"""
OUTPUT = r"""                        let place = guest.place
                        let birth = guest.began
                        let end = state.publish_until
                        std.sys.Stdio.write_out("L $place $birth $now $end\n") ?? ()"""


def amend(room, shutdown, arm):
    traced = arm.endswith(("_trace", "_start"))
    if arm.startswith(LEAD):
        room = change(room, "priv fn join_group(listener: Acceptor, guest: Guest, existing: u64)",
                      WINDOW + """priv fn join_group(listener: Acceptor, guest: Guest, existing: u64,
                   publishing: u64, mark: u64)""")
        room = change(room, "join_group(listener, guest, state.group_until)",
                      "join_group(listener, guest, state.group_until, state.publishing, state.publish_until)")
        room = change(room, """    let held = listener.claim.load(.SeqCst)
    if held == 0 { return 0 }
    let now = std.sys.Clock.now()
    if !claim_live(held, now) || now < guest.began + CROWD_INTERVAL_NS || !has_queued_peer(listener) { return 0 }
    if drain_end(listener, held) <= now { return 0 }""",
                      """    let now = std.sys.Clock.now()
    if now < guest.began + CROWD_INTERVAL_NS || !has_queued_peer(listener) { return 0 }
    let waiting = now < mark && publishing != guest.place && listener.room.table.with { table =>
        table.seats[publishing] is .None
    }
    let held = listener.claim.load(.SeqCst)
    if !waiting && (!claim_live(held, now) || drain_end(listener, held) <= now) { return 0 }""")
        before = "        match (pop_ready(mut state))"
        shutdown = change(shutdown, before, "        let ordinary = state.held_returns == 0\n"+before)
        step = "                if !quick && listener.room.free.load(.SeqCst) > 1"
        shutdown = change(shutdown, step, MARK.replace("TRACE", OUTPUT if traced else "") + step)
    if arm.endswith(("_pause", "_start")):
        # Intervene once on the first third GET. Only the fixture has
        # this traffic shape. The decision under test never uses it.
        room = change(room, "    held_returns: u64 = 0,", "    held_returns: u64 = 0,\n    tested: bool = false,")
        shutdown = change(delay(shutdown, traced),
                          """let stall = state.held_returns == 6 && state.publish_until != 0 &&
                    state.publishing == guest.place""",
                          """let stall = !state.tested && guest.used == 2
                if stall { state.tested = true }""")
    return room, shutdown


def build(folder, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    binary = folder/arm/"blood"
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        configure(root, "fence_trace" if arm.endswith(("_trace", "_start")) else "fence")
        paths = [root/"src/blood"/name for name in ("room.blood", "shutdown.blood")]
        for path, code in zip(paths, amend(*(p.read_text() for p in paths), arm), strict=True):
            path.write_text(code)
            print(arm, path.name, sha256(path.read_bytes()).hexdigest(), flush=True)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(arm, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in sys.argv[2:] or ARMS:
        build(Path(sys.argv[1]).resolve(), arm)
