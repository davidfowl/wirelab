"""Insert a controlled worker delay after handoff. Preserve the §661 watcher otherwise."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_budget.build import acknowledged, change, fifo, group, prepare
from ..drain_clock.build import diagnostic, seat

ARMS = ("fifo_delay", "fence_delay", "fifo_wait", "fence_wait", "fence", "fifo_trace", "fence_trace")


def fence(room):
    # Keep the marker while the bounded group is live. Never add to
    # the group cutoff. An ordinary put-back need not ring the watch.
    room = change(room, "state.publish_until = std.sys.Clock.now() + 10000000",
                  "state.publish_until = state.group_until")
    room = change(room, "if pending { state.publish_until } else { drain }",
                  "if pending { revisit_pending(now, state.publish_until) } else { drain }")
    return change(room, "priv fn group_end(", """priv fn revisit_pending(now: u64, end: u64) -> u64 {
    if end <= now || end - now <= 10000000 { end } else { now + 10000000 }
}

priv fn group_end(""")


def trace(room):
    room = seat.with_output(room, ["welcome", "pop_ready"])
    room = change(room, "                    state.group_until = hold", r"""                    let slot = guest.place
                    let birth = guest.began
                    let held = state.held_returns
                    let joined = std.sys.Clock.now()
                    std.sys.Stdio.write_out("J $slot $birth $held $hold $joined\n") ?? ()
                    state.group_until = hold""")
    room = change(room, "            state.release_one = true", r"""            let prior = state.publishing
            let mark = state.publish_until
            let stop = state.group_until
            let full: u64 = if crowded { 1 } else { 0 }
            let missing: u64 = if pending { 1 } else { 0 }
            std.sys.Stdio.write_out("G $now $prior $mark $drain $stop $full $missing\n") ?? ()
            state.release_one = true""")
    return change(room, "        state.held_returns -= 1", r"""        let held = state.held_returns
        let slot = state.due[held - 1].place
        let birth = state.due[held - 1].began
        let grant: u64 = if state.release_one { 1 } else { 0 }
        let stop = state.group_until
        let stamp = std.sys.Clock.now()
        std.sys.Stdio.write_out("P $slot $birth $held $grant $stop $stamp\n") ?? ()
        state.held_returns -= 1""")


def delay(code, traced):
    code = change(code, "                if !quick && listener.room.free.load(.SeqCst) > 1",
                  """                let stall = state.held_returns == 6 && state.publish_until != 0 &&
                    state.publishing == guest.place
                if !quick && listener.room.free.load(.SeqCst) > 1""")
    start = "let before = std.sys.Clock.now()" if traced else ""
    end = r"""let after = std.sys.Clock.now()
                    let slot = guest.place
                    let birth = guest.began
                    std.sys.Stdio.write_out("S $slot $birth $before $after\n") ?? ()""" if traced else ""
    return change(code, "                return .Serve(move guest)", """
                if stall {
                    """ + start + "\n" + seat.pause(35) + """
                    """ + end + """
                }
                return .Serve(move guest)""")


def configure(root, arm):
    traced = arm.endswith(("_trace", "_delay"))
    if traced:
        diagnostic(root)
    room = root / "src/blood/room.blood"
    shutdown = root / "src/blood/shutdown.blood"
    text = fifo(acknowledged(group(room.read_text())))
    if arm.startswith("fence"):
        text = fence(text)
    room.write_text(trace(text) if traced else text)
    code = change(shutdown.read_text(), "match (pop_due(mut state))", "match (pop_ready(mut state))")
    if traced:
        code = change(code, "                if guest.used == 0 {", r"""                if guest.used > 0 {
                    let worker = std.sys.Clock.now()
                    let slot = guest.place
                    let birth = guest.began
                    let used = guest.used
                    std.sys.Stdio.write_out("V $slot $birth $used $worker\n") ?? ()
                }
                if guest.used == 0 {""")
    shutdown.write_text(delay(code, traced) if arm.endswith(("_delay", "_wait")) else code)
    for path in (room, shutdown):
        print(arm, path.name, sha256(path.read_bytes()).hexdigest(), flush=True)


def build(folder, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    binary = folder / arm / "blood"
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        configure(root, arm)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(arm, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in sys.argv[2:] or ARMS:
        build(Path(sys.argv[1]).resolve(), arm)
