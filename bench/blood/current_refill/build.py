"""Build disposable listeners against the same shipping tree."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..return_seat import build as seat

PIN = "e97c19116c06a5eaff883df6c3e7c0f90c47b65a"
WATCH = "946682be53e3a80f6c4fbc7025cb875dd7c163420beb974ace75e8b4f2e1b2ec"
ARMS = ("stock", "refill", "veto")
WINDOWS = ("bounded", "long")


def protect(room, name):
    # Apply the same veto to the oldest at notice, confirmation and each
    # retirement. A protected oldest cannot be bypassed by a younger peer.
    change = seat.change
    room = change(room, "idle_count(table, now, quiet)", "idle_count(table, now, quiet, moved)")
    room = change(room, "longest(table, now, quiet)", "longest(table, now, quiet, moved)")
    room = change(room, "fn idle_count(table: view Table, now: u64, quiet: u64)",
                  "fn idle_count(table: view Table, now: u64, quiet: u64, moved: u64)")
    room = change(room, "fn longest(table: view Table, now: u64, quiet: u64)",
                  "fn longest(table: view Table, now: u64, quiet: u64, moved: u64)")
    room = change(room, """    let count: u64 = 0
    for i in 0..table.seats.len() {
        if table.seats[i] is .Some(guest) && eligible_idle(guest, now, quiet) { count += 1 }
    }
    count""", """    let count: u64 = 0
    let since = NEVER
    for i in 0..table.seats.len() {
        if table.seats[i] is .Some(guest) && eligible_idle(guest, now, quiet) {
            count += 1
            if guest.since < since { since = guest.since }
        }
    }
    if count != 0 && protected_wait(since, moved, now) { return 0 }
    count""")
    bound = "600000000" if name == "bounded" else "QUIET_NS"
    return change(room, "    found\n}", f"""    if found is .Some(_) && protected_wait(since, moved, now) {{ return .None }}
    found
}}

priv fn protected_wait(since: u64, moved: u64, now: u64) -> bool {{
    moved != 0 && moved >= since && now - since < {bound}
}}""")


def prepare(root, name):
    if name not in ARMS + WINDOWS:
        raise ValueError(name)
    data = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=seat.ROOT)
    subprocess.run(["tar", "-xC", root], input=data, check=True)
    if name == "stock":
        return
    patch = Path(__file__).with_name("watch.patch")
    subprocess.run(["git", "apply", "--unidiff-zero", patch], cwd=root, check=True)
    room = root/"src/blood/room.blood"
    if sha256(room.read_bytes()).hexdigest() != WATCH:
        raise ValueError("different watch")
    if name in WINDOWS:
        room.write_text(protect(room.read_text(), name))
    if name == "veto":
        check = "        if !has_queued_peer(listener) { return }\n"
        room.write_text(seat.change(room.read_text(), check, ""))
    idle = root/"src/blood/idle.blood"
    text = seat.change(idle.read_text(), seat.CHECK,
                       "    let observed = listener.room.table.with { table => table.departures }\n"
                       "    if !is_full(listener) { return false }\n" + seat.CHECK)
    idle.write_text(seat.change(text, seat.PUBLISH, seat.COMMIT) + seat.HELPER)


def build(out, name):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        prepare(root, name)
        example = root/"examples/blood"
        db = root/"db"
        db.mkdir()
        for args in (["check"], ["lint"], ["build", "-o", "probe"]):
            subprocess.run(["blood", "--db", db, *args], cwd=example, check=True)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example/"probe", out/name)
        print(name, sha256((out/name).read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    for arm in (WINDOWS if sys.argv[2:] == ["--windows"] else ARMS):
        build(Path(sys.argv[1]), arm)
