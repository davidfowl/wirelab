"""Build disposable full-workspace watchers, preserving the original pressure rules."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from ..production import ROOT, probe, watcher

REFRESH = "        next = listener.room.table.with { table => table.next }\n        now = std.sys.Clock.now()"
HOLD = """        if (try std.sys.Poll.open()) is .Ok(timer) {
            let events: Vec<std.sys.PollEvent> = []
            let _ = try std.sys.Poll.wait(mut timer, mut events, .Some(35000000))
            let _ = try std.sys.Poll.close(mut timer)
        }"""
ARMS = ("early", "fresh", "early_hold", "fresh_hold")


def adjust(source, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    if arm.endswith("_hold"):
        line = "        state.crowd = now + GRACE_NS"
        source = probe.change(source, line, line + "\n" + HOLD)
    if arm.startswith("early"):
        source = probe.change(source, REFRESH, REFRESH.splitlines()[0])
    return source


def build(out, name):
    arm = name.removesuffix("_trace")
    dest = out / name
    dest.mkdir()
    files = subprocess.check_output(["git", "archive", "d00f7bf3", "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", dest], input=files, check=True)
    room = dest / "src/blood/room.blood"
    room.write_text(adjust(watcher(room.read_text()), arm))
    if arm != name:
        from .instrument import record
        record(dest)
    print(name, "watcher", sha256(room.read_bytes()).hexdigest(), flush=True)
    (dest / "db").mkdir()
    example = dest / "examples/blood"
    subprocess.run(["blood", "--db", dest / "db", "build", "-o", "probe"], cwd=example, check=True)
    print(name, "binary", sha256((example / "probe").read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for name in sys.argv[2:]:
        build(Path(sys.argv[1]).resolve(), name)
