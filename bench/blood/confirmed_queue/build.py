"""Change only the next scan after a protected turn has filled its quota."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..announced_turn import build as base
from ..reuse_clock.trial import protect

CONTROL = base.ORDERED
SHORT = "confirmed"
REUSE = "reuse"
TRACE = base.TRACE
REARM = "rearm"


def schedule(code):
    return base.seat.change(code, """        state.turn_floor = finished + CROWD_INTERVAL_NS
        state.crowd = following_scan(state.first_scan, finished)""",
        """        // Recheck demand immediately after a protected cohort makes room.
        // A fresh notice must still wait the entire confirmation period.
        if moved != 0 && since <= moved {
            state.turn_floor = finished + GRACE_NS
            state.crowd = finished
        } else {
            state.turn_floor = finished + CROWD_INTERVAL_NS
            state.crowd = following_scan(state.first_scan, finished)
        }""")


def extend(code):
    # Include the same owner age check at notice as at final selection.
    change = base.seat.change
    code = change(code, "fn oldest_idle(table: view Table) -> u64 {",
                  "fn oldest_idle(table: view Table) -> (u64, u64) {\n    let requests: u64 = 0")
    code = change(code, """            since = guest.since
        }
    }
    since
}""", """            since = guest.since
            requests = guest.used
        }
    }
    (since, requests)
}""")
    code = change(code, "    let (since, observed) =", "    let ((since, requests), observed) =")
    code = change(code, "    let protected = since != NEVER && moved >= since && moved != 0 && (now < since || protected_wait(since, moved, now))",
                  """    let protected = since != NEVER && (awaiting_reuse(requests, since, now) ||
        (moved >= since && moved != 0 && (now < since || protected_wait(since, moved, now))))""")
    code = change(code, "    let due = since + CROWD_INTERVAL_NS", "    let due = since + 400000000")
    return change(code, "        if moved != 0 && since <= moved {",
                  "        if requests != 0 || (moved != 0 && since <= moved) {")


def instrument(root):
    base.seat.instrument(root)
    path = root/"src/blood/room.blood"
    code = base.seat.with_output(path.read_text(), ["make_room", "give_up", "accept_some"])
    change = base.seat.change
    code = change(code, "        state.noticed = true", r"""        std.sys.Stdio.write_out("N $now $moved $since $observed\n") ?? ()
        state.noticed = true""")
    code = change(code, "    let filled: u64 = 0", r"""    std.sys.Stdio.write_out("T $now $moved $since $share $observed\n") ?? ()
    let filled: u64 = 0""")
    # No output between the final readiness check and the release.
    code = change(code, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r"""    let since = guest.since
    let birth = guest.began
    let before = std.sys.Clock.now()
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let ended = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $birth $since $before $ended\n") ?? ()
    .None""")
    path.write_text(code)


def build(folder, name):
    if name == CONTROL:
        return base.build(folder, name)
    binary = folder/name/"blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = base.seat.prepare(Path(tmp), base.PLAIN, base.PIN)
        path = root/"src/blood/room.blood"
        if name in (REUSE, TRACE, REARM):
            path.write_text(protect(path.read_text()))
        base.recheck(root, True)
        code = schedule(path.read_text())
        path.write_text(extend(code) if name in (REUSE, TRACE, REARM) else code)
        if name == REARM:
            idle = root/"src/blood/idle.blood"
            marker = "        listener.moved.store(std.sys.Clock.now(), .SeqCst)"
            idle.write_text(base.seat.change(idle.read_text(), marker, marker + """
        // The previous claimant made a vacancy. After refill, a worker
        // may check demand again in the same millisecond.
        listener.probed.store(0, .SeqCst)"""))
        if name == TRACE:
            instrument(root)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args], cwd=root/"examples/blood", check=True)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in (SHORT, CONTROL, REUSE, TRACE, REARM):
        build(Path(sys.argv[1]).resolve(), arm)
