"""Rebuild the prior native listener and trace its closing and queue clocks."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..confirmed_queue import build as prior
from . import overlap

seat = prior.base.seat
change = seat.change
CONTROL = prior.REARM


def prepare(tmp):
    root = seat.prepare(tmp, prior.base.PLAIN, prior.base.PIN)
    path = root/"src/blood/room.blood"
    path.write_text(prior.protect(path.read_text()))
    prior.base.recheck(root, True)
    path.write_text(prior.extend(prior.schedule(path.read_text())))
    idle = root/"src/blood/idle.blood"
    marker = "        listener.moved.store(std.sys.Clock.now(), .SeqCst)"
    idle.write_text(change(idle.read_text(), marker, marker + """
        // The previous claimant made a vacancy. After refill, a worker
        // may check demand again in the same millisecond.
        listener.probed.store(0, .SeqCst)"""))
    return root


def diagnostic(root):
    prior.instrument(root)
    path = root/"src/blood/shutdown.blood"
    source = path.read_text()
    code = source
    for line in source.splitlines():
        if line.startswith(("priv fn visit_guest<", "priv fn end_upload<", "priv fn abandon<")):
            code = change(code, line, change(line, "needs { ", "needs { std.sys.Stdio, "))
    marker = "    if !visit.parked { begin_close(listener, mut guest, options, std.sys.Clock.now()) }"
    path.write_text(change(code, marker, marker + r"""
    if !visit.parked {
        let slot = guest.place
        let birth = guest.began
        let due = guest.until
        let wait = options.drain_timeout_ms
        let ended = std.sys.Clock.now()
        std.sys.Stdio.write_out("C $slot $birth $due $wait $ended\n") ?? ()
    }"""))
    path = root/"src/blood/room.blood"
    code = seat.with_output(path.read_text(), ["look_at_clock", "check_clock"])
    path.write_text(change(code,
        "            if guest.closing && guest.until <= now { vacate(listener, mut table, move guest) }",
        r"""            if guest.closing && guest.until <= now {
                let slot = guest.place
                let birth = guest.began
                let due = guest.until
                let before = std.sys.Clock.now()
                vacate(listener, mut table, move guest)
                let after = std.sys.Clock.now()
                std.sys.Stdio.write_out("D $slot $birth $due $now $before $after\n") ?? ()
            }"""))


def build(folder, arm):
    binary = folder/arm/"blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        if arm.startswith("overlap"):
            path = root/"src/blood/room.blood"
            path.write_text(overlap.apply(path.read_text()))
        if arm.endswith("_trace"):
            diagnostic(root)
            if arm.startswith("overlap"):
                code = change(path.read_text(), "            state.second_scan = now\n            state.crowd = confirm_after(state.first_scan, now + GRACE_NS / 2)", r"""            std.sys.Stdio.write_out("P $now $moved $since $observed\n") ?? ()
            state.second_scan = now
            state.crowd = confirm_after(state.first_scan, now + GRACE_NS / 2)""")
                if arm == "overlap_gap_trace":
                    # Make the post-refill interval observable to a loopback client.
                    marker = "    if is_full(listener) && has_queued_peer(listener) {"
                    code = change(code, marker, r"""    if rolling {
        let pause = std.sys.Clock.now()
        std.sys.Stdio.write_out("H $pause $observed\n") ?? ()
""" + seat.pause(90) + r"""
        let resume = std.sys.Clock.now()
        std.sys.Stdio.write_out("J $resume $observed\n") ?? ()
    }
""" + marker)
                path.write_text(code)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args], cwd=root/"examples/blood", check=True)
    print(arm, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for name in ("rearm_trace", CONTROL, "overlap", "overlap_trace", "overlap_gap_trace"):
        build(Path(sys.argv[1]).resolve(), name)
