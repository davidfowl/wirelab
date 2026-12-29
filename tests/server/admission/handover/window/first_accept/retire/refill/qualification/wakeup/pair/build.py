"""Move the next observation while preserving both minimum intervals."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from ..known.build import checked, trial
from ...poll.build import HOLD

change = trial.probe.change
EARLIER = """priv fn following_scan(first: u64, finished: u64) -> u64 {
    let due = first + CROWD_INTERVAL_NS
    if due > finished { due } else { finished }
}

priv fn confirm_after(first: u64, floor: u64) -> u64 {
    let due = first + GRACE_NS
    if due > floor { due } else { floor }
}"""


def paired(source):
    if sha256(source.encode()).hexdigest() not in (
            "5be96ae563665e71aa72a51ff6a52248d7935fdafc9b3d20c7ebcd2414fce252",
            "1144a964952b0746e18e5e45ed046d90faeab6b8e743712c75b138ced8ce2c21"):  # After #396.
        raise ValueError("different wake watcher")
    source = change(source, "    noticed: bool = false,", """    noticed: bool = false,
    first_scan: u64 = 0,
    turn_floor: u64 = 0,""")
    source = change(source, "        state.crowd = now + GRACE_NS", """        state.first_scan = now
        state.crowd = confirm_after(now, state.turn_floor)""")
    source = change(source, "        state.crowd = following_scan(std.sys.Clock.now())", """        let finished = std.sys.Clock.now()
        state.turn_floor = finished + CROWD_INTERVAL_NS
        state.crowd = following_scan(state.first_scan, finished)""")
    source, end = source.split("// Only after every attempted retirement")
    if not end.strip().endswith("finished + (CROWD_INTERVAL_NS - GRACE_NS)\n}"):
        raise ValueError("different scan")
    return source + EARLIER + "\n"


def instrument(dest, pair, delay):
    trial.record(dest)
    room = dest/"src/blood/room.blood"
    source = room.read_text()
    if not pair:
        source = change(source, "        state.crowd = following_scan(std.sys.Clock.now())", """        let finished = std.sys.Clock.now()
        state.crowd = following_scan(finished)""")
    schedule = "        state.crowd = following_scan(" + ("state.first_scan, " if pair else "") + "finished)"
    source = change(source, schedule, schedule + r"""
        let due = state.crowd
        std.sys.Stdio.write_out("F $finished $due\n") ?? ()""")
    if delay:
        # Delay finishing each successful refill and the next observation.
        # The second delay starts after waiting for that observation's timer.
        source = change(source, "        let finished = std.sys.Clock.now()", HOLD + """
        let finished = std.sys.Clock.now()
        state.pause_scan = true""")
        source = change(source, "    noticed: bool = false,", """    noticed: bool = false,
    pause_scan: bool = false,""")
        source = change(source, "    gather_strays(listener, options, mut state)\n    let now", """    gather_strays(listener, options, mut state)
    if state.pause_scan && std.sys.Clock.now() >= state.crowd {
        state.pause_scan = false
""" + HOLD + """
    }
    let now""")
    room.write_text(source)


def build(root, name):
    pair = name.startswith("pair")
    if name not in ("pair", "pair_trace", "prior_trace", "pair_delay_trace", "prior_delay_trace"):
        raise ValueError(name)
    dest = root/name
    dest.mkdir()
    files = subprocess.check_output(["git", "archive", "c49d9c92", "*.blood"], cwd=trial.ROOT)
    subprocess.run(["tar", "-xC", dest], input=files, check=True)
    room = dest/"src/blood/room.blood"
    source = checked(trial.wakeup(trial.watcher(room.read_text())))
    room.write_text(paired(source) if pair else source)
    if name.endswith("_trace"):
        instrument(dest, pair, "_delay" in name)
    print(name, "watcher", sha256(room.read_bytes()).hexdigest(), flush=True)
    (dest/"db").mkdir()
    example = dest/"examples/blood"
    subprocess.run(["blood", "--db", dest/"db", "build", "-o", "probe"], cwd=example, check=True)
    print(name, "binary", sha256((example/"probe").read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for name in sys.argv[2:]:
        build(Path(sys.argv[1]).resolve(), name)
