"""Prepare the existing idle checks for the two changed fault sites."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window.watch.batch.qualification.controls import function, policy
from ..return_seat.build import change, ROOT
from .build import PIN

ROOM = "ecc86194bd96213241d019ea9ef2587a33c4a6e88a8532e0454605feb4cc7b40"
IDLE = "8ad39380ae534c11aa70d137011f99b73a62bfafdfa55402aa5c5d1a7cbfd5cd"
SCRIPT = "evidence/check-idle-slots.py"


def original(file):
    return subprocess.check_output(["git", "show", f"{PIN}:{file}"], cwd=ROOT, text=True)


def adapt(room, idle):
    if sha256(room.encode()).hexdigest() != ROOM or sha256(idle.encode()).hexdigest() != IDLE:
        raise ValueError("different candidate")
    source = original("src/blood/room.blood")
    if function(source, "give_up") != function(room, "give_up"):
        raise ValueError("different final poll")
    # Fail to look for a waiter on both initial observations and at refill.
    guard = 'WATCH, " || !has_queued_peer(listener) {", " {", EARLY'
    script = change(original(SCRIPT), guard,
                    'WATCH, ".Ok(waiting) => .Some(waiting)", ".Ok(waiting) => .Some(true)", ' + guard)
    # Raising the budget alone still leaves the one-for-one recheck.
    # Reuse the old whole-table fault and leave the final read intact.
    loop = "    let share = "
    current = function(room, "make_room")
    old = function(policy(source, "bounded"), "make_room")
    before = current[current.index(loop):]
    after = "    let share = listener.room.table.with { table => table.seated }\n" + old.split(loop)[1].split("\n", 1)[1]
    return change(script, '"let share = if seated / 8 > 1 { seated / 8 } else { 1 }", "let share = seated"',
                  f"{before!r}, {after!r}")


def install(dest):
    script = adapt(*[(dest / f"src/blood/{name}.blood").read_text() for name in ("room", "idle")])
    # Serialize just the live checks. Keep each compiler on its own core
    # and use a fresh database for each temporary package.
    script = change(script, '["blood", "build", "-o", "hello"]',
                    '["blood", "--db", str(root / "db"), "build", "-o", "hello"]')
    script = change(script, '        idle_slots.check(name)', '''        import fcntl, os
        cpus = os.sched_getaffinity(0)
        with open(os.environ["TIMING_LOCK"], "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            os.sched_setaffinity(0, {0, 1})
            try:
                idle_slots.check(name)
            finally:
                os.sched_setaffinity(0, cpus)''')
    path = dest / SCRIPT
    path.parent.mkdir(exist_ok=True)
    with path.open("x") as out:
        out.write(script)


if __name__ == "__main__":
    install(Path(sys.argv[1]))
