"""Build the prior watch and a deadline for the first eligible owner in isolated copies."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.pair import build as prior

PIN = "1fa39ac09f8e152c8bb395d0a87ef364a0df4eba"
ORIGINAL = "5da678dcbfa269fc13f4b841d9062c6c321062d9"
ROOT = prior.trial.ROOT
change = prior.change
HELPERS = """priv fn oldest_idle(table: view Table) -> u64 {
    let since = NEVER
    for i in 0..table.seats.len() {
        if table.seats[i] is .Some(guest) && !guest.closing && guest.upload is .None && guest.since < since {
            since = guest.since
        }
    }
    since
}

// Request a new check only. No eligibility survives the wait.
priv fn next_age(now: u64, since: u64, moved: u64, first: u64) -> u64 {
    let ordinary = now + CROWD_INTERVAL_NS
    if since == NEVER { return ordinary }
    let due = since + CROWD_INTERVAL_NS
    if moved != 0 && moved >= since {
        due = since + 600000000
        if moved + 400000000 > due { due = moved + 400000000 }
    }
    if first + CROWD_INTERVAL_NS > due { due = first + CROWD_INTERVAL_NS }
    if now < due && due < ordinary { due } else { ordinary }
}

"""


def watcher(source, age):
    base = prior.paired(prior.checked(prior.trial.wakeup(prior.trial.watcher(source))))
    if not age:
        return base
    base = change(base, "priv fn make_room(", HELPERS + "priv fn make_room(")
    base = change(base, """    let oldest = listener.room.table.with { table => longest(table, now, quiet, moved) }
    state.awaiting_arrival = false
    let eligible = !(oldest is .None) && !claim_live(listener.claim.load(.SeqCst), now)""",
                  """    let since = listener.room.table.with { table => oldest_idle(table) }
    state.awaiting_arrival = false
    let claimed = claim_live(listener.claim.load(.SeqCst), now)
    let eligible = since != NEVER && now >= since + quiet && !protected_wait(since, moved, now) && !claimed""")
    return change(base, """        state.awaiting_arrival = arm
        state.noticed = false
        state.crowd = now + CROWD_INTERVAL_NS""",
                  """        state.awaiting_arrival = arm
        state.crowd = if !eligible && !claimed && !state.noticed {
            next_age(now, since, moved, state.first_scan)
        } else { now + CROWD_INTERVAL_NS }
        state.noticed = false""")


def prepare(root, name, revision):
    if name not in ("pair", "age", "age_trace", "age_delay_trace"):
        raise ValueError(name)
    dest = root / name
    dest.mkdir(parents=True)
    archive = subprocess.check_output(["git", "archive", revision, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", dest], input=archive, check=True)
    room = dest / "src/blood/room.blood"
    room.write_text(watcher(room.read_text(), name != "pair"))
    if name.endswith("_trace"):
        prior.instrument(dest, True, name == "age_delay_trace")
        room.write_text(change(room.read_text(), """            next_age(now, since, moved, state.first_scan)""", r"""            let first = state.first_scan
            let due = next_age(now, since, moved, first)
            std.sys.Stdio.write_out("D $now $since $moved $first $due\n") ?? ()
            due"""))
    print(name, "source", sha256(room.read_bytes()).hexdigest(), flush=True)
    return dest


def build(root, name, revision):
    dest = prepare(root, name, revision)
    example = dest / "examples/blood"
    (dest / "db").mkdir()
    for args in (["check"], ["lint"], ["build", "-o", "probe"]):
        subprocess.run(["blood", "--db", dest / "db", *args], cwd=example, check=True)
    print(name, "binary", sha256((example / "probe").read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    pin = {"original": ORIGINAL, "current": PIN}[sys.argv[2]]
    for mode in sys.argv[3:]:
        build(folder, mode, pin)
