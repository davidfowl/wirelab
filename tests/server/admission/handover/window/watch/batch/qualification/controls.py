"""Prepare the existing idle-slot controls in a disposable refill build."""
import argparse
from pathlib import Path

from tests.server.admission.handover.window import preimage
from ...boundary import function
from ..build import ROOT, patch, policy, probe


def adapt(checker, original, room):
    if room == original:
        return checker
    if room != patch(original, wide=True):
        raise ValueError("unknown watcher")
    # The new recheck should catch a stale first observation. To recreate
    # the fault of never looking, remove both queue checks.
    guard = " || !has_queued_peer(listener) {"
    parts = []
    for clock in ("now", "std.sys.Clock.now()"):
        prefix = f"claim_live(listener.claim.load(.SeqCst), {clock})"
        parts.append(f'WATCH, "{prefix}{guard}", "{prefix} {{"')
    checker = probe.change(checker, f'WATCH, "{guard}", " {{", EARLY',
                           ", ".join(parts) + ", EARLY")

    # An unlimited budget alone would still retire just one peer for one
    # waiter. Restore the old batch loop with its whole-table fault, keeping
    # the same post-handover protection and readiness poll.
    old = function(policy(original, "bounded"), "make_room")
    current = function(room, "make_room")
    loop = "    let share = "
    before = current[current.index(loop):]
    changed = "    let share = listener.room.table.with { table => table.seated }\n" + old.split(loop)[1].split("\n", 1)[1]
    return probe.change(checker, '"let share = if seated / 8 > 1 { seated / 8 } else { 1 }", "let share = seated"',
                        f"{before!r}, {changed!r}")


def install(dest):
    name = "src/blood/room.blood"
    script = Path("evidence/check-idle-slots.py")
    text = adapt(preimage.source(preimage.CHECKER), preimage.source(preimage.ROOM), (dest / name).read_text())
    (dest / script).parent.mkdir(exist_ok=True)
    with (dest / script).open("x") as output:
        output.write(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    install(parser.parse_args().dest)
