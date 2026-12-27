"""Isolate the two final decisions on the shipping Blood source."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window.first_accept.build import instrument, change, with_output, ROOT
from tests.server.admission.handover.window.first_accept.retire.refill.qualification.poll.build import HOLD

from ..eligibility.build import watcher

PIN = "9624ea8b57ac381f2b9e5a13913d99430c9c2048"
SESSION = "83ef9cd442e3d949bf281e8ab5ff9fe3998e8683"
LINE = "    let (_, won) = listener.claim.compare_exchange(held, claim_word(now, index), .SeqCst, .SeqCst)"
PUBLISH = LINE + """
    if !won { return false }
    listener.moved.store(now, .SeqCst)
    true"""
COMMIT = """    listener.room.table.with { table =>
        if !allow_claim(observed, table.departures, is_full(listener)) { return false }
        let stamp = std.sys.Clock.now()
        let (_, won) = listener.claim.compare_exchange(held, claim_word(stamp, index), .SeqCst, .SeqCst)
        if !won { return false }
        listener.moved.store(stamp, .SeqCst)
        true
    }"""
CHECK = "    if claim_live(held, now) || !has_queued_peer(listener) { return false }"
CHOOSE = "            let found = longest(table, now, quiet)"
GUARD = """            if table.departures != observed || !is_full(listener) ||
                listener.moved.load(.SeqCst) != moved ||
                claim_live(listener.claim.load(.SeqCst), std.sys.Clock.now()) { return Option<Guest>.None }
"""
HELPER = """
priv fn allow_claim(observed: u64, departures: u64, full: bool) -> bool {
    full && observed == departures
}
"""


def protect(idle, room, refill):
    idle = change(idle, CHECK, "    let observed = listener.room.table.with { table => table.departures }\n    if !is_full(listener) { return false }\n"+CHECK)
    idle = change(idle, PUBLISH, COMMIT) + HELPER
    room = change(room, "    vacant: Vec<u64>,", "    vacant: Vec<u64>,\n    departures: u64 = 0,")
    room = change(room, "    leave_place(listener, place)", "    table.departures += 1\n    leave_place(listener, place)")
    if refill:
        room = change(room, "    let oldest = listener.room.table.with { table => longest(table, now, quiet, moved) }",
                      "    let (oldest, observed) = listener.room.table.with { table => (longest(table, now, quiet, moved), table.departures) }")
        room = change(room, "    let eligible = !(oldest is .None)", "    let eligible = is_full(listener) && !(oldest is .None)")
        # Accept one connection after every retirement. Only the watch can
        # refill. Credit its own completed refills, never another departure.
        check = GUARD.replace("!= observed", "!= observed + filled").replace(
            "return Option<Guest>.None", "return (Option<Guest>.None, false)")
        return idle, change(room, CHOOSE[:-1]+", moved)", check+CHOOSE[:-1]+", moved)")
    room = change(room, """    let quiet = patience(listener.moved.load(.SeqCst), now)
    let (oldest, seated) = listener.room.table.with { table => (longest(table, now, quiet), table.seated) }""",
                  """    let moved = listener.moved.load(.SeqCst)
    let quiet = patience(moved, now)
    let (oldest, seated, observed) = listener.room.table.with { table => (longest(table, now, quiet), table.seated, table.departures) }""")
    room = change(room, "    if oldest is .None ||", "    if !is_full(listener) || oldest is .None ||")
    return idle, change(room, CHOOSE, GUARD + CHOOSE)


def pause(ms):
    return HOLD.replace("35000000", str(ms*1000000))


def diagnose(dest, safe, refill):
    instrument(dest)
    lib = dest/"src/blood"
    path = lib/"shutdown.blood"
    fields = ("saw", "resumed", "published", "completed", "released", "decision")
    additions = "".join(f"    {k}: std.sync.Atomic<u64> = std.sync.Atomic.new<u64>(0),\n" for k in fields)
    path.write_text(change(path.read_text(), "priv struct Acceptor {\n", "priv struct Acceptor {\n"+additions))
    path = lib/"idle.blood"
    idle = path.read_text()
    # No worker diagnostic output or pause under the table lock.
    original = COMMIT if safe else PUBLISH
    result = "    let commit = " + COMMIT.strip() if safe else LINE + """
    if won { listener.moved.store(now, .SeqCst) }
    let commit = won"""
    idle = change(idle, original, """    let sample = index == 0 && listener.saw.load(.SeqCst) == 0
    if sample {
        listener.saw.store(std.sys.Clock.now(), .SeqCst)
        if listener.connections == 8 {
""" + pause(350) + """
        } else if listener.connections == 9 {
""" + pause(165) + """
        }
        listener.resumed.store(std.sys.Clock.now(), .SeqCst)
    }
""" + result + """
    if sample {
        listener.published.store(listener.moved.load(.SeqCst), .SeqCst)
        listener.completed.store(std.sys.Clock.now(), .SeqCst)
        listener.decision.store(if commit { 1 } else { 2 }, .SeqCst)
    }
    commit""")
    path.write_text(change(idle, "    // The vacancy is visible,", """    if place == 0 && listener.saw.load(.SeqCst) != 0 {
        listener.released.store(std.sys.Clock.now(), .SeqCst)
    }
    // The vacancy is visible,"""))
    path = lib/"room.blood"
    room = with_output(path.read_text(), ["make_room", "give_up"] + (["accept_some"] if refill else []))
    room = change(room, "        state.noticed = true", r'''        std.sys.Stdio.write_out("N $now\n") ?? ()
        state.noticed = true''')
    marker = "    let share = listener.room.table" if refill else "    let share = if seated"
    room = change(room, marker, """    let confirmed = std.sys.Clock.now()
    if listener.connections == 9 {
""" + pause(300) + r'''
    }
    let resumed = std.sys.Clock.now()
    std.sys.Stdio.write_out("T $now $confirmed $resumed\n") ?? ()
''' + marker)
    room = change(room, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r"""    let began = guest.began
    let checked = std.sys.Clock.now()
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let ended = std.sys.Clock.now()
    std.sys.Stdio.write_out("R $place $began $checked $ended\n") ?? ()
    .None""")
    path.write_text(change(room, "    // Before looking at the table,", r"""    let decision = listener.decision.swap(0, .SeqCst)
    if decision != 0 {
        let saw = listener.saw.load(.SeqCst)
        let resumed = listener.resumed.load(.SeqCst)
        let published = listener.published.load(.SeqCst)
        let completed = listener.completed.load(.SeqCst)
        std.sys.Stdio.write_out("C $saw $resumed $published $completed $decision\n") ?? ()
    }
    let released = listener.released.swap(0, .SeqCst)
    if released != 0 { std.sys.Stdio.write_out("L $released\n") ?? () }
    // Before looking at the table,"""))


def prepare(root, name, revision=PIN):
    if name not in ("stock", "safe", "stock_trace", "safe_trace", "refill", "refill_trace", "pair"):
        raise ValueError(name)
    dest = root/name
    dest.mkdir(parents=True)
    data = subprocess.check_output(["git", "archive", revision, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", dest], input=data, check=True)
    refill = name.startswith("refill")
    if refill or name == "pair":
        room = dest/"src/blood/room.blood"
        room.write_text(watcher(room.read_text(), False))
    safe = name.startswith("safe") or refill
    if safe:
        lib = dest/"src/blood"
        paths = [lib/file for file in ("idle.blood", "room.blood")]
        for path, text in zip(paths, protect(*(p.read_text() for p in paths), refill), strict=True):
            path.write_text(text)
    if name.endswith("_trace"):
        diagnose(dest, safe, refill)
    return dest


def build(root, name, revision):
    dest = prepare(root, name, revision)
    example = dest/"examples/blood"
    db = dest/"db"
    db.mkdir()
    for args in (["check"], ["lint"], ["build", "-o", "probe"]):
        subprocess.run(["blood", "--db", db, *args], cwd=example, check=True)
    print(name, sha256((example/"probe").read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    root, name, *args = sys.argv[1:]
    if args not in ([], ["--session"]):
        raise ValueError(args)
    build(Path(root).resolve(), name, SESSION if args else PIN)
