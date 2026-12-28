"""Record physical retirements and successful replacements on one native watcher."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window import preimage
from ......clock.replay import ordered, require
from ....observe import with_output
from ...build import ROOT, patch, probe
from ...replay import sockets
from ...run import trial

CASES = ((16, 3), (512, 1), (512, 8), (512, 33), (512, 65))


def build(dest):
    preimage.prepare(dest)
    path = dest / "src/blood/shutdown.blood"
    path.write_text(with_output(path.read_text(), ["with_watch"]))
    path = dest / "src/blood/room.blood"
    source = with_output(patch(path.read_text(), wide=True),
                         ["guard_watch", "guard_open", "keep_for_workers", "keep_watch",
                          "make_room", "give_up", "accept_clients", "accept_some"])
    # Stamp after the actual state changes, never between the last poll and
    # vacating. A failed registration that returns the slot is not an admission.
    source = probe.change(source, "    vacate(listener, mut table, move guest)\n    .None",
                          r'''    vacate(listener, mut table, move guest)
    let stamp = std.sys.Clock.now()
    std.sys.Stdio.write_out("retire $place $stamp\n") ?? ()
    .None''')
    source = probe.change(source, "if watched is .Err(_) { vacate(listener, mut table, move guest) } else { sit(mut table, move guest) }",
                          r'''if watched is .Err(_) { vacate(listener, mut table, move guest) } else {
                sit(mut table, move guest)
                let stamp = std.sys.Clock.now()
                std.sys.Stdio.write_out("accept $place $stamp\n") ?? ()
            }''')
    path.write_text(source)
    print(probe.compile_example(dest))


def record(binary, slots, waiting):
    # The watcher writes to the child's stdout. trial stops the watcher
    # before the child prints its observations.
    output = subprocess.check_output([sys.executable, "-m", __spec__.name, str(binary), "--child",
                                      str(slots), str(waiting)], text=True)
    *lines, last = output.splitlines()
    events = [[kind, int(place), int(stamp)] for kind, place, stamp in map(str.split, lines)]
    ordered([stamp for _, _, stamp in events])
    # One readiness connection, then one request/reply per owner, in order.
    warm, events = events[:slots + 1], events[slots + 1:]
    require(all(kind == "accept" for kind, _, _ in warm), "retirement before pressure")
    owners = [place for _, place, _ in warm[1:]]
    require(sorted(owners) == list(range(slots)), "missing incumbent slot")
    row = dict(json.loads(last), slots=slots, waiting=waiting, owners=owners, events=events,
               sha256=sha256(binary.read_bytes()).hexdigest())
    sockets(row, slots, waiting)
    require(len(row["closed"]) == waiting and len(events) == 2 * waiting, "unexpected displacement")
    for i, client in enumerate(row["closed"]):
        retire, accept = events[2 * i:2 * i + 2]
        require(retire[:2] == ["retire", owners[client]] and accept[:2] == ["accept", owners[client]],
                "expected retirement and replacement of the same incumbent")
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--child", type=int, nargs=2)
    args = parser.parse_args()
    dest = args.work.resolve()
    if args.build:
        build(dest)
    elif args.child:
        print(json.dumps(trial(dest, *args.child)))
    else:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1")
        for pair in CASES:
            print(json.dumps(record(dest / "examples/blood/probe", *pair), separators=(",", ":")), flush=True)
