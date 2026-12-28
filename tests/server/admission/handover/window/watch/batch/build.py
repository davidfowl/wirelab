"""Change only a disposable copy of the Blood watcher used by the 600 ms trial."""
import argparse
from hashlib import sha256
from pathlib import Path

from tests.server.admission.handover.window import preimage
from ..build import ROOT, policy, probe

BUDGET = """
// Count ordinary candidates before any post-handover veto or final poll.
priv fn retirement_budget(table: view Table, now: u64, quiet: u64) -> u64 {
    let eligible: u64 = 0
    for i in 0..table.seats.len() {
        // Use the same predicate as longest with its initial cutoff. A
        // partially read head is parked too, but never idle (#291).
        if table.seats[i] is .Some(guest) && !guest.closing && guest.upload is .None && guest.since < NEVER && now >= guest.since + quiet {
            eligible += 1
        }
    }
    if eligible == 0 { return 0 }
    let share = eligible / 8
    if share == 0 { 1 } else if share > 32 { 32 } else { share }
}
"""


def patch(source, *, wide=False):
    change = probe.change
    source = policy(source, "bounded")
    source = change(source, "!guest.closing && guest.since < since", "!guest.closing && guest.upload is .None && guest.since < since")
    source = change(source, """// Up to an eighth of the waiting connections go at once, as in nginx's
// ngx_drain_connections, so a long queue does not wait one interval each.
// The longest waiting go first (#55, #264).""", """// Retire the longest waiting eligible peer first (#55, #264). Refill
// each vacancy before considering another retirement. The turn budget
// follows nginx's ngx_drain_connections, with a local cap of 64 (#303).""")
    source = change(source, "if full && now >= state.crowd { make_room(listener, mut state, now) }",
                    """if full && now >= state.crowd {
        make_room(listener, options, control, mut state, now)
        // An inline accept may install an earlier deadline.
        next = listener.room.table.with { table => table.next }
        now = std.sys.Clock.now()
    }""")
    source = change(source, "priv fn make_room(listener: Acceptor, mut state: Watch, now: u64) needs { ",
                    "priv fn make_room(listener: Acceptor, options: ServerOptions, control: view Shutdown, "
                    "mut state: Watch, now: u64) needs { PeerAddress, ")
    source = change(source, "let (oldest, seated) = listener.room.table.with { table => "
                    "(longest(table, now, quiet, moved), table.seated) }",
                    "let oldest = listener.room.table.with { table => longest(table, now, quiet, moved) }")
    source = change(source, """    let share = if seated / 8 > 1 { seated / 8 } else { 1 }
    for _ in 0..share {
        let called = listener.room.table.with { table =>""",
                    """    let share = listener.room.table.with { table => retirement_budget(table, now, quiet) }
    for _ in 0..share {
        if control.retire.is_set() || control.is_stopping() || now < state.rearm { return }
        if listener.moved.load(.SeqCst) != moved { return }
        if !is_full(listener) || claim_live(listener.claim.load(.SeqCst), std.sys.Clock.now()) || !has_queued_peer(listener) { return }
        let called = listener.room.table.with { table =>
            if table.vacant.len() != 0 { return (Option<Guest>.None, false) }""")
    source = change(source, "let called = listener.room.table.with { table =>\n            if table.vacant",
                    "let (called, freed) = listener.room.table.with { table =>\n            if table.vacant")
    source = change(source, "if found is .Some(place) { give_up(listener, mut table, place) } else { Option<Guest>.None }",
                    """let job = if found is .Some(place) { give_up(listener, mut table, place) } else { Option<Guest>.None }
            (move job, table.vacant.len() == 1)""")
    source = change(source, """        if move called is .Some(guest) { send_job(listener, .Serve(move guest)) }
    }
}

// Bytes""", """        if move called is .Some(guest) {
            send_job(listener, .Serve(move guest))
            continue
        }
        // No vacancy means there was no longer an eligible peer.
        if !freed || is_full(listener) || control.retire.is_set() || control.is_stopping() { return }
        accept_some(listener, options, mut state, 1)
        if !is_full(listener) { return }
    }
}

// Bytes""")
    [signature] = [s for s in source.splitlines() if s.startswith("priv fn accept_clients(")]
    one = signature.replace("accept_clients(", "accept_some(").replace("state: Watch)", "state: Watch, count: u64)")
    budget = change(BUDGET, "share > 32 { 32 }", "share > 64 { 64 }") if wide else BUDGET
    return change(source, "    for _ in 0..ACCEPT_BATCH {",
                  "    accept_some(listener, options, mut state, ACCEPT_BATCH)\n}\n\n" + one +
                  "\n    for _ in 0..count {") + budget


def build(work, wide):
    name = "wide" if wide else "refill"
    dest = work / name
    preimage.prepare(dest)
    path = dest / "src/blood/room.blood"
    path.write_text(patch(path.read_text(), wide=wide))
    binary = probe.compile_example(dest)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--wide", action="store_true")
    args = parser.parse_args()
    build(args.work, args.wide)
