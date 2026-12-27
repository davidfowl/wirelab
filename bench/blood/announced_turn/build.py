"""Build isolated copies of the guarded Blood example. Diagnostic output is for ordering only."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..eligibility.build import HELPERS
from ..return_seat import build as seat
from ..public_refill.build import PIN

PLAIN = "refill"
TRACE = "refill_trace"
EARLY = "recheck"
ORDERED = "ordered"


def recheck(root, ordered):
    """Bring forward only the scan for an owner protected after handover."""
    path = root/"src/blood/room.blood"
    code = seat.change(path.read_text(), "priv fn make_room(", HELPERS + "priv fn make_room(")
    code = seat.change(code, """    let (oldest, observed) = listener.room.table.with { table => (longest(table, now, quiet, moved), table.departures) }
    state.awaiting_arrival = false
    let eligible = is_full(listener) && !(oldest is .None) && !claim_live(listener.claim.load(.SeqCst), now)""",
        """    let (since, observed) = listener.room.table.with { table => (oldest_idle(table), table.departures) }
    state.awaiting_arrival = false
    let full = is_full(listener)
    let claimed = claim_live(listener.claim.load(.SeqCst), now)
    let protected = since != NEVER && moved >= since && moved != 0 && protected_wait(since, moved, now)
    let eligible = full && since != NEVER && now >= since + quiet && !protected && !claimed""")
    if ordered:
        # A worker can publish a newer idle stamp after the listener sampled now.
        code = seat.change(code, "moved != 0 && protected_wait(since, moved, now)",
                           "moved != 0 && (now < since || protected_wait(since, moved, now))")
    path.write_text(seat.change(code, """        state.awaiting_arrival = arm
        state.noticed = false
        state.crowd = now + CROWD_INTERVAL_NS""",
        """        state.awaiting_arrival = arm
        state.crowd = if full && protected && !claimed && !state.noticed {
            next_age(now, since, moved, state.first_scan)
        } else { now + CROWD_INTERVAL_NS }
        state.noticed = false"""))


def instrument(root):
    seat.instrument(root)
    path = root/"src/blood/room.blood"
    code = seat.with_output(path.read_text(), ["make_room", "give_up", "accept_some"])
    # Snapshot the actual oldest peer under the existing table lock.
    code = seat.change(code,
        "    let (oldest, observed) = listener.room.table.with { table => (longest(table, now, quiet, moved), table.departures) }",
        """    let (oldest, observed, slot, birth, idle) = listener.room.table.with { table =>
        let choice = longest(table, now, quiet, moved)
        if choice is .Some(place) && table.seats[place] is .Some(guest) {
            (choice, table.departures, place, guest.began, guest.since)
        } else { (choice, table.departures, NEVER, NEVER, NEVER) }
    }""")
    code = seat.change(code, "        state.noticed = true", r'''        std.sys.Stdio.write_out("N $now $moved $slot $birth $idle $observed\n") ?? ()
        state.noticed = true''')
    code = seat.change(code, "    let filled: u64 = 0", r'''    std.sys.Stdio.write_out("T $now $moved $share $observed\n") ?? ()
    let filled: u64 = 0''')
    # Leave the readiness check and slot release contiguous.
    code = seat.change(code, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let since = guest.since
    let began = guest.began
    let before = std.sys.Clock.now()
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let ended = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $since $before $ended\n") ?? ()
    .None''')
    path.write_text(code)


def build(folder, name):
    binary = folder/name/"blood"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = seat.prepare(Path(tmp), PLAIN, PIN)
        if name == TRACE:
            instrument(root)
        elif name in (EARLY, ORDERED):
            recheck(root, name == ORDERED)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args], cwd=root/"examples/blood", check=True)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in (PLAIN, TRACE, EARLY, ORDERED):
        build(Path(sys.argv[1]).resolve(), arm)
