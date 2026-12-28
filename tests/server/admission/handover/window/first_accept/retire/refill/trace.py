"""Record the full eligible cohort and actual slot replacement on the same watch."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window import preimage
from ....watch.observe import with_output
from ..bursts import burst, require
from .build import combined, ROOT, probe

CASES = ((8, 8), (512, 1), (512, 65))


def build(dest):
    preimage.prepare(dest)
    for name in ("listener", "shutdown"):
        path = dest / f"src/blood/{name}.blood"
        source = path.read_text()
        for line in source.splitlines():
            if line.startswith(("pub fn listen", "pub fn RequestBodyBudget.listen", "priv fn run_room<",
                                "priv fn room_workers<", "priv fn serve_forever<", "priv fn with_watch(")):
                source = probe.change(source, line, probe.change(line, "needs { ", "needs { std.sys.Stdio, "))
        path.write_text(source)
    path = dest / "src/blood/room.blood"
    source = with_output(combined(path.read_text()), [
        "guard_watch", "guard_open", "keep_for_workers", "keep_watch", "make_room",
        "give_up", "accept_clients", "accept_some",
    ])
    change = probe.change
    source = change(source, "now: u64, quiet: u64) -> u64 {",
                    "now: u64, quiet: u64) -> u64 needs { std.sys.Stdio } {")
    source = change(source, "        let watched = try watch(mut state.poll, peer, place)",
                    r'''        std.sys.Stdio.write_out("A $place $now $count\n") ?? ()
        let watched = try watch(mut state.poll, peer, place)''')
    source = change(source, "        state.noticed = true", r'''        std.sys.Stdio.write_out("N $now $moved\n") ?? ()
        state.noticed = true''')
    source = change(source, "            eligible += 1", r'''            eligible += 1
            let since = guest.since
            let began = guest.began
            std.sys.Stdio.write_out("E $i $began $since\n") ?? ()''')
    source = change(source, "    let filled: u64 = 0", r'''    std.sys.Stdio.write_out("T $now $moved $quiet $share\n") ?? ()
    let filled: u64 = 0''')
    source = change(source, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let began = guest.began
    let since = guest.since
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let after = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $since $after\n") ?? ()
    .None''')
    path.write_text(source)
    print("watcher", sha256(path.read_bytes()).hexdigest(), flush=True)
    binary = probe.compile_example(dest)
    print("binary", sha256(binary.read_bytes()).hexdigest())


def record(work, slots, waiting):
    # The watcher alone writes the events. Its process terminates before
    # the child prints the ordinary client's final observations.
    out = subprocess.check_output([sys.executable, "-B", "-m", __spec__.name, work, "--child",
                                   str(slots), str(waiting)], text=True)
    *lines, last = out.splitlines()
    row = json.loads(last)
    row["events"] = [[tag, *map(int, values)] for tag, *values in (line.split() for line in lines)]
    return row


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ["--build"]:
        build(work/"trace")
    elif sys.argv[2:3] == ["--child"]:
        slots, waiting = map(int, sys.argv[3:])
        print(json.dumps(burst(work, (0, slots, waiting, "whole", "trace"))))
    else:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1")
        for point in CASES:
            print(json.dumps(record(work, *point), separators=(",", ":")), flush=True)
