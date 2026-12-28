"""Compare the disposable 64-attempt watcher with Wait.lean and Batch.lean."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from ...boundary import LIB, function, samples, thresholds
from ..build import patch, probe


def budgets(counts):
    # An empty queue lets Lean return the budget without assuming any closes.
    args = [str(n) for count in counts for n in (count, 0, 0)]
    model = Path(__file__).parents[1] / "Batch.lean"
    cmd = ["lean", "-DwarningAsError=true", "--run", model, "64", *args]
    for line in subprocess.check_output(cmd, text=True).splitlines():
        cap, closed = map(int, line.split())
        if closed:
            raise ValueError("closed without a waiting peer")
        yield cap


def fixture(rows, counts):
    change = probe.change
    idle = preimage.source(preimage.IDLE)
    room = patch(preimage.source(preimage.ROOM), wide=True)
    print("wide room.blood", sha256(room.encode()).hexdigest(), flush=True)
    constants = [s for s in idle.splitlines() if s.startswith("priv const ")]
    [never] = [s for s in room.splitlines() if s.startswith("priv const NEVER:")]
    wait = function(room, "protected_wait")
    select = function(room, "longest")
    cap = function(room, "retirement_budget")
    code = ["namespace wire", *constants, never, """
priv struct Guest { since: u64, closing: bool, upload: Option<u64> = .None }
priv struct Table { seats: Vec<Option<Guest>> }
""", function(idle, "patience"), wait, select, cap]
    # Run controls in the same binary so compiler errors cannot pass as witnesses.
    code.extend([
        change(change(wait, "protected_wait", "extra_tick"), "since < 600000000", "since <= 600000000"),
        change(change(select, "longest", "late"), "protected_wait", "extra_tick"),
        change(change(select, "longest", "skip"), "guest.since + quiet {",
               "guest.since + quiet && !protected_wait(guest.since, moved, now) {"),
        change(change(select, "longest", "take_upload"), "guest.upload is .None && ", ""),
        change(change(cap, "retirement_budget", "count_upload"), "guest.upload is .None && ", ""),
        change(change(cap, "retirement_budget", "closing"), "!guest.closing && ", ""),
        change(change(cap, "retirement_budget", "partial"),
               "guest.since < NEVER && now >= guest.since + quiet",
               "(guest.since == NEVER || now >= guest.since + quiet)"),
        change(change(cap, "retirement_budget", "narrow"), "share > 64 { 64 }", "share > 32 { 32 }"),
    ])
    code.append("""
priv fn mixed() -> Vec<Option<Guest>> {
    let seats: Vec<Option<Guest>> = []
    seats.push(.None)
    seats.push(.Some(Guest { since: 0, closing: true }))
    seats.push(.Some(Guest { since: NEVER, closing: false }))
    move seats
}

priv fn rank(since: u64, now: u64, moved: u64, expected: u64, allowed: bool) {
    let seats = mixed()
    let younger = if since == now { since } else { since + 1 }
    seats.push(.Some(Guest { since: younger, closing: false }))
    seats.push(.Some(Guest { since: since, closing: false }))
    seats.push(.Some(Guest { since: since, closing: false }))
    let table = Table { seats: move seats }
    let quiet = patience(moved, now)
    assert quiet == expected
    let choice = longest(table, now, quiet, moved)
    if choice is .Some(index) {
        assert allowed
        assert index == 4
    } else { assert !allowed }
    if moved == since && now == since + 599999999 {
        assert !allowed
        let picked = skip(table, now, quiet, moved)
        assert (picked ?? NEVER) == 3
    }
    if moved == since && now == since + 600000000 {
        assert allowed
        assert late(table, now, quiet, moved) is .None
    }
}

priv fn budget(count: u64, expected: u64) {
    let seats = mixed()
    seats.push(.Some(Guest { since: 1, closing: false }))
    for _ in 0..count { seats.push(.Some(Guest { since: 0, closing: false })) }
    // A parked upload or reply ordinarily has since == NEVER. Even a
    // stale finite mark must not make its reserved bytes disposable.
    seats.push(.Some(Guest { since: 0, closing: false, upload: .Some(1) }))
    let table = Table { seats: move seats }
    let now = CROWD_INTERVAL_NS
    let quiet = patience(0, now)
    assert retirement_budget(table, now, quiet) == expected
    if count == 0 {
        assert expected == 0
        assert longest(table, now, quiet, 0) is .None
        assert closing(table, now, quiet) == 1
        assert partial(table, now, quiet) == 1
        assert count_upload(table, now, quiet) == 1
        assert take_upload(table, now, quiet, 0) is .Some(_)
    }
    if count == 512 {
        assert expected == 64
        assert narrow(table, now, quiet) == 32
    }
}

test "oldest choice and veto" {""")
    for stamps, line in zip(rows, thresholds(rows), strict=True):
        quiet, _, bounded, _ = line.split()
        code.append(f"    rank({', '.join([*map(str, stamps), quiet, bounded])})")
    code.extend(['}', '', 'test "mixed table budgets" {'])
    for count, cap in zip(counts, budgets(counts), strict=True):
        code.append(f"    budget({count}, {cap})")
    return "\n".join([*code, "}", ""])


def compare():
    rows = list(dict.fromkeys(samples()))
    counts = [0, 1, *(n + d for n in range(8, 529, 8) for d in (-1, 0, 1)), 1024]
    for age in (599_999_999, 600_000_000):
        if not any(moved == since and now - since == age for since, now, moved in rows):
            raise ValueError("missing handover control")
    source = fixture(rows, counts)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "package.blood").write_bytes((LIB / "package.blood").read_bytes())
        (folder / "check.blood").write_text(source)
        print(f"{len(rows)} triples, {len(counts)} budgets", flush=True)
        subprocess.run(["blood", "test", "--engine", "native", "--release"],
                       cwd=folder, timeout=180, check=True)


if __name__ == "__main__":
    compare()
