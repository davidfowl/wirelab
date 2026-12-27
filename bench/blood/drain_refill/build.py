"""Try one direct admission using the existing nonblocking accept path."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_events.build import change, configure, prepare

ARMS = ("fence_inline_delay", "fence_inline_trace", "fence_inline_wait", "fence_inline")
DECISION = """priv fn refill_live(now: u64, retry: u64, stop: u64) -> bool {
    retry <= now && now < stop
}

"""
OBSERVE = r"""
        let held = state.held_returns
        let cutoff = state.group_until
        let filled: u64 = if inline_full { 1 } else { 0 }
        std.sys.Stdio.write_out("I $held $before $now $retry $cutoff $prior $next $filled\n") ?? ()"""
SKIPPED = r"""
        let at = std.sys.Clock.now()
        std.sys.Stdio.write_out("K $at\n") ?? ()"""


def amend(room, traced):
    room = change(room, "priv fn keep_watch(", DECISION + "priv fn keep_watch(")
    marker = "    if full && now >= state.crowd {"
    room = change(room, marker, """    let inline_full = false
    if !full && state.held_returns != 0 && !state.release_one &&
        refill_live(now, state.rearm, state.group_until) &&
        !listener.room.guarding.load(.SeqCst) && !listener.room.handed.is_set() &&
        !control.retire.is_set() && !control.is_stopping() {
        // A vacancy was visible under the table lock. Only this
        // watch accepts. Leave failure and retry to accept_some.
""" + ("""        let prior = next
        let before = now
        let retry = state.rearm
""" if traced else "") + """        accept_some(listener, options, mut state, 1)
        next = listener.room.table.with { table => table.next }
        now = std.sys.Clock.now()
        inline_full = is_full(listener)""" + (OBSERVE if traced else "") + """
    }
""" + marker)
    marker = "    if crowded && !handed && state.crowd < until { until = state.crowd }"
    return change(room, marker, """    // The ordinary grant must already exist. No earlier report
    // or other ready job may be discarded by skipping this poll.
    if inline_full && crowded && state.release_one && state.events.len() == 0 &&
        state.due.len() == state.held_returns && !handed &&
        !control.retire.is_set() && !control.is_stopping() {""" + (SKIPPED if traced else "") + """
        return true
    }
""" + marker)


def build(folder, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    binary = folder / arm / "blood"
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        configure(root, arm)
        room = root / "src/blood/room.blood"
        room.write_text(amend(room.read_text(), arm.endswith(("_trace", "_delay"))))
        print(arm, "inline", sha256(room.read_bytes()).hexdigest(), flush=True)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(arm, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in sys.argv[2:] or ARMS:
        build(Path(sys.argv[1]).resolve(), arm)
