"""Record the watcher's own clock operands in a separate diagnostic build."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile

from tests.server.admission.handover.window import preimage
from ...clock.replay import require
from ...run import listener
from ..gap.identity.capture import wave
from .build import ROOT, policy, probe


def with_output(source, names):
    for name in names:
        [line] = [x for x in source.splitlines() if x.startswith(f"priv fn {name}(")]
        source = probe.change(source, line, probe.change(line, "needs { ", "needs { std.sys.Stdio, "))
    return source


def build(dest):
    preimage.prepare(dest)
    path = dest / "src/blood/shutdown.blood"
    path.write_text(with_output(path.read_text(), ["with_watch"]))
    path = dest / "src/blood/room.blood"
    source = with_output(policy(path.read_text(), "bounded"),
                         ["guard_watch", "guard_open", "keep_for_workers", "keep_watch", "make_room", "give_up"])
    change = probe.change
    source = change(source, "moved: u64) -> Option<u64> {", "moved: u64) -> (Option<u64>, u64) {")
    source = change(source, "{ return .None }\n    found\n}",
                    "{ return (.None, since) }\n    (found, since)\n}")
    source = change(source, "let (oldest, seated) =", "let (result, seated) =")
    source = change(source, "    if oldest is .None ||", r'''    let (oldest, since) = result
    if since != NEVER {
        let eligible: u64 = if oldest is .Some(_) { 1 } else { 0 }
        std.sys.Stdio.write_out("scan $since $now $moved $eligible\n") ?? ()
    }
    if oldest is .None ||''')
    source = change(source, "        state.noticed = true", r'''        std.sys.Stdio.write_out("notice $since $now $moved 1\n") ?? ()
        state.noticed = true''')
    source = change(source, "let found = longest(", "let (found, _) = longest(")
    # Sample the guest actually taken, after the fresh ranking. Never
    # insert diagnostic output between the readiness check and vacating.
    source = change(source, "give_up(listener, mut table, place)", "give_up(listener, mut table, place, now, moved)")
    source = change(source, "place: u64) -> Option<Guest> needs { std.sys.Stdio,",
                    "place: u64, now: u64, moved: u64) -> Option<Guest> needs { std.sys.Stdio,")
    source = change(source, "    if ready_now(guest.peer) { return .Some(move guest) }\n    vacate(listener, mut table, move guest)",
                    r'''    let stamp = guest.since
    if ready_now(guest.peer) {
        std.sys.Stdio.write_out("rescue $stamp $now $moved 1\n") ?? ()
        return .Some(move guest)
    }
    vacate(listener, mut table, move guest)
    std.sys.Stdio.write_out("vacate $stamp $now $moved 1\n") ?? ()''')
    path.write_text(source)
    print(probe.compile_example(dest))


def run(binary, delay):
    row = dict(delay_ms=delay, starts=[], initial=[], passed=False)
    with TemporaryFile() as log, listener(str(binary), output=log) as (_, port):
        wave(port, row)
        lines = os.pread(log.fileno(), os.fstat(log.fileno()).st_size, 0).decode().splitlines()
    row["passed"] = row["waiter_ok"] and "reuse_error" not in row
    row["events"] = [[event, *map(int, data)] for event, *data in (line.split() for line in lines)]
    row["sha256"] = sha256(binary.read_bytes()).hexdigest()
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    dest = args.work.resolve() / "diagnostic"
    if args.build:
        build(dest)
    else:
        require(__debug__ and os.sched_getaffinity(0) == {0}, "enable assertions and pin CPU 0")
        for delay in (0, 550, 550, 0):
            print(json.dumps(run(dest / "examples/blood/probe", delay), separators=(",", ":")), flush=True)
