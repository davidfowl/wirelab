"""Protect the first eligible owner in a batch before dispatch."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_overlap import build as prior
from ..drain_overlap.build import LEAD, change, configure, prepare

CANDIDATE = "fence_collect"
CONTROL = "fence_pop"
ARMS = tuple(a+s for s in ("_trace", "_one_trace", "_all_trace") for a in (CONTROL, CANDIDATE)) + (CANDIDATE,)

BATCH = r"""                if guest.used == 2 {
                    let slot = guest.place
                    let birth = guest.began
                    let limit: u64 = if most == 0 { 0 } else if most == 1 { 1 } else { 2 }
                    std.sys.Stdio.write_out("B $slot $birth $turn $n $count $limit\n") ?? ()
                }
"""
FIRST = """                if hold == 0 && most != 0 && state.due.len() == 0 &&
                    event.readable && !ended && guest.used != 0 && guest.head.len() == 0 &&
                    guest.upload is .None && is_full(listener) {
                    let now = std.sys.Clock.now()
                    if now >= guest.began + CROWD_INTERVAL_NS && has_queued_peer(listener) {
                        state.publishing = guest.place
                        state.publish_until = lead_end(now, guest.until)
                        seeded = state.publish_until != 0
TRACE
                    }
                }
"""


def amend(room, shutdown, arm):
    traced = arm.endswith("_trace")
    room, shutdown = prior.amend(room, shutdown, LEAD + ("_trace" if traced else ""))
    before = "                let hold = if most != 0 && state.held_returns < 7 &&"
    count = "    let clients = false\n    let count = state.events.len()"
    if "_one_" in arm:
        shutdown = change(shutdown, "welcome(listener, mut state, if quick { NEVER } else { 1 })",
                          "welcome(listener, mut state, 1)")
    if "_all_" in arm:
        shutdown = change(shutdown, "welcome(listener, mut state, if quick { NEVER } else { 1 })",
                          "welcome(listener, mut state, NEVER)")
    if traced:
        room = change(room, count, "    let turn = std.sys.Clock.now()\n"+count)
        room = change(room, before, BATCH+before)
    if arm.startswith(CANDIDATE):
        room = change(room, count, "    let seeded = false\n"+count)
        room = change(room, "state.due.len() == state.held_returns && !state.release_one",
                      """(state.due.len() == state.held_returns ||
                     (seeded && state.due.len() == state.held_returns + 1)) && !state.release_one""")
        line = "                if hold != 0 {"
        room = change(room, line, FIRST.replace("TRACE", prior.OUTPUT if traced else "")+line)
        room = change(room, "The held prefix is the entire stack at join.",
                      "A same-turn leader stays on top of the held prefix.")
        room = change(room, "for k in 0..state.held_returns {",
                      "let depth = state.due.len()\n                    for k in 0..depth {")
        shutdown = change(shutdown, "        let ordinary = state.held_returns == 0\n", "")
        shutdown = change(shutdown, prior.MARK.replace("TRACE", prior.OUTPUT if traced else ""), "")
    return room, shutdown


def build(folder, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    binary = folder/arm/"blood"
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        configure(root, "fence_trace" if arm.endswith("_trace") else "fence")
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
