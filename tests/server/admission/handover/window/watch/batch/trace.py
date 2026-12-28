"""Compare native one-turn counts to the fixed-queue model on a separate build."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window import preimage
from ....clock.replay import require
from ..observe import with_output
from .build import ROOT, patch, probe
from .run import trial

CASES = ((16, 1), (16, 3), (512, 1), (512, 32), (512, 33), (512, 65))


def build(dest, wide):
    preimage.prepare(dest)
    path = dest / "src/blood/shutdown.blood"
    path.write_text(with_output(path.read_text(), ["with_watch"]))
    path = dest / "src/blood/room.blood"
    source = with_output(patch(path.read_text(), wide=wide),
                         ["guard_watch", "guard_open", "keep_for_workers", "keep_watch", "make_room"])
    change = probe.change
    source = change(source, "now: u64, quiet: u64) -> u64 {", "now: u64, quiet: u64) -> (u64, u64) {")
    source = change(source, "if eligible == 0 { return 0 }", "if eligible == 0 { return (0, 0) }")
    limit = 64 if wide else 32
    line = "if share == 0 { 1 } else if share > %d { %d } else { share }" % (limit, limit)
    source = change(source, line, f"(eligible, {line})")
    source = change(source, "let share = listener.room.table.with", "let (eligible, share) = listener.room.table.with")
    source = change(source, "    for _ in 0..share {", r'''    std.sys.Stdio.write_out("turn $now $eligible $share\n") ?? ()
    for _ in 0..share {''')
    source = change(source, "        accept_some(listener, options, mut state, 1)", r'''        accept_some(listener, options, mut state, 1)
        let filled: u64 = if is_full(listener) { 1 } else { 0 }
        std.sys.Stdio.write_out("refill $now $filled\n") ?? ()''')
    path.write_text(source)
    print(probe.compile_example(dest))


def record(binary, slots, waiting):
    # The server inherits the child's stdout. trial() terminates it before
    # the child writes the final JSON line, so output cannot interleave.
    output = subprocess.check_output([sys.executable, "-m", __spec__.name, str(binary), "--child",
                                      str(slots), str(waiting)], text=True)
    *events, last = output.splitlines()
    turns = []
    for line in events:
        kind, *values = line.split()
        if kind == "turn":
            stamp, eligible, share = map(int, values)
            turns.append(dict(stamp=stamp, eligible=eligible, budget=share, filled=[]))
        else:
            stamp, filled = map(int, values)
            require(kind == "refill" and turns and turns[-1]["stamp"] == stamp, "unexpected event")
            turns[-1]["filled"].append(filled)
    return dict(json.loads(last), slots=slots, waiting=waiting, turns=turns,
                sha256=sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--wide", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--child", type=int, nargs=2)
    args = parser.parse_args()
    dest = args.work.resolve() / ("wide-turns" if args.wide else "turns")
    if args.build:
        build(dest, args.wide)
    elif args.child:
        print(json.dumps(trial(args.work, *args.child)))
    else:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1")
        for pair in CASES:
            row = record(dest / "examples/blood/probe", *pair)
            print(json.dumps(row, separators=(",", ":")), flush=True)
