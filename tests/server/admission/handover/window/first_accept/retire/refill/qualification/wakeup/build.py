"""Use a disposable full workspace. Only an empty demand check may arm a wake."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from ..production import CANDIDATES, ROOT, probe, watcher
from ..poll.instrument import record, with_output


def wakeup(source):
    if sha256(source.encode()).hexdigest() not in CANDIDATES.values():
        raise ValueError("different preimage")
    change = probe.change
    source = change(source, "    noticed: bool = false,", """    noticed: bool = false,
    awaiting_arrival: bool = false,""")
    source = change(source, """    if oldest is .None || claim_live(listener.claim.load(.SeqCst), now) || !has_queued_peer(listener) {""",
                    """    state.awaiting_arrival = false
    let eligible = !(oldest is .None) && !claim_live(listener.claim.load(.SeqCst), now)
    if !eligible || !has_queued_peer(listener) {
        state.awaiting_arrival = eligible && !state.noticed""")
    source = change(source, "    if crowded || handed || now < state.rearm { unlisten(listener, mut state) }",
                    """    if !crowded || handed || now < state.rearm { state.awaiting_arrival = false }
    if (crowded && !state.awaiting_arrival) || handed || now < state.rearm { unlisten(listener, mut state) }""")
    source = change(source, "else if (try relisten(listener, mut state)) is .Err(_) { state.rearm",
                    "else if (try relisten(listener, mut state)) is .Err(_) { state.awaiting_arrival = false\n        state.rearm")
    return change(source, "    state.events.clear()\n    clients", """    state.events.clear()
    if clients && state.awaiting_arrival {
        // A hint to look again. Never skip confirmation or a successful turn's cooldown.
        state.awaiting_arrival = false
        state.crowd = 0
    }
    clients""")


def build(folder, name):
    if name not in ("wake", "wake_trace"):
        raise ValueError(name)
    dest = folder / name
    dest.mkdir()
    files = subprocess.check_output(["git", "archive", "6027e479", "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", dest], input=files, check=True)
    room = dest / "src/blood/room.blood"
    room.write_text(wakeup(watcher(room.read_text())))
    if name == "wake_trace":
        record(dest)
        source = with_output(room.read_text(), ["welcome"])
        room.write_text(probe.change(source, "        state.crowd = 0", r'''        let event = std.sys.Clock.now()
        let due = state.crowd
        std.sys.Stdio.write_out("E $event $due\n") ?? ()
        state.crowd = 0'''))
    print(name, "watcher", sha256(room.read_bytes()).hexdigest(), flush=True)
    (dest / "db").mkdir()
    example = dest / "examples/blood"
    subprocess.run(["blood", "--db", dest / "db", "build", "-o", "probe"], cwd=example, check=True)
    print(name, "binary", sha256((example / "probe").read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for name in sys.argv[2:]:
        build(Path(sys.argv[1]).resolve(), name)
