"""Trace the last queue observation and the slot through its next watch."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .build import prepare, seat
from .capture import burst, require, run

ARMS = ("refill", "veto")
change = seat.change


def instrument(dest, arm):
    seat.instrument(dest)
    path = dest/"src/blood/room.blood"
    room = seat.with_output(path.read_text(), ["make_room", "give_up", "accept_some"])
    room = change(room, "        state.noticed = true", r'''        std.sys.Stdio.write_out("N $now\n") ?? ()
        state.noticed = true''')
    room = change(room, "    let filled: u64 = 0", r'''    std.sys.Stdio.write_out("T $now $share\n") ?? ()
    let filled: u64 = 0''')
    guard = "        if !is_full(listener) || claim_live(listener.claim.load(.SeqCst), std.sys.Clock.now())"
    poll = " || !has_queued_peer(listener)"
    decision = "if has_queued_peer(listener) { 1 } else { 0 }" if arm == "refill" else "2"
    end = " { return }"
    room = change(room, guard + (poll if arm == "refill" else "") + end,
                  guard + end + "\n        let demand: u64 = " + decision + r'''
        let checked = std.sys.Clock.now()
        std.sys.Stdio.write_out("D $filled $demand $checked\n") ?? ()
        if demand == 0 { return }''')
    room = change(room, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r'''    let began = guest.began
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    let ended = std.sys.Clock.now()
    let count = table.departures
    std.sys.Stdio.write_out("R $place $began $ended $count\n") ?? ()
    .None''')
    room = change(room, "        let .Some(peer) = move arrived else {", r'''        let .Some(peer) = move arrived else {
            let empty = std.sys.Clock.now()
            let retry = state.rearm
            std.sys.Stdio.write_out("E $place $took $empty $retry\n") ?? ()''')
    room = change(room, "        let watched = try watch(mut state.poll, peer, place)",
                  """        let watched = try watch(mut state.poll, peer, place)
        let success: u64 = if watched is .Err(_) { 0 } else { 1 }""")
    end = """            table.space[place] = false
            if watched is .Err(_) { vacate(listener, mut table, move guest) } else { sit(mut table, move guest) }
        }"""
    path.write_text(change(room, end, end + r'''
        let stored = std.sys.Clock.now()
        std.sys.Stdio.write_out("S $place $now $success $stored\n") ?? ()'''))


def build(folder, arm):
    binary = folder/(arm+"_trace")
    if binary.exists():
        raise FileExistsError(binary)
    with TemporaryDirectory() as tmp:
        dest = prepare(Path(tmp), arm)
        instrument(dest, arm)
        for args in (["check"], ["lint"], ["build", "-o", str(binary)]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args], cwd=dest/"examples/blood", check=True)
    print(binary.name, sha256(binary.read_bytes()).hexdigest(), flush=True)


def child(binary, waiting):
    ports = []

    class Client(run.Client):
        def __init__(self, port):
            super().__init__(port)
            ports.append(self.peer.getsockname()[1])

    with patch.object(run, "Client", Client):
        row = burst(binary, 24, waiting)
    print(json.dumps(dict(row, ports=ports)))


def collect(folder, arm, waiting):
    binary = folder/(arm+"_trace")
    digest = sha256(binary.read_bytes()).hexdigest()
    cmd = [sys.executable, "-B", "-m", __spec__.name, binary, "child", str(waiting)]
    *lines, last = subprocess.check_output(cmd, text=True).splitlines()
    row = json.loads(last)
    ports = row.pop("ports")
    require(len(ports) == len(set(ports)) == 24+waiting, "client identity")
    events = []
    for line in lines:
        tag, *raw = line.split()
        args = list(map(int, raw))
        if tag == "A":
            args[2] = ports.index(args[2]) if args[2] in ports else -1
        events.append([tag, *args])
    require(digest == sha256(binary.read_bytes()).hexdigest(), "changed trace")
    return dict(arm=arm, slots=24, waiting=waiting, sha256=digest, events=events, **row)


def capture(folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    failed = False
    for waiting in (1, 2):
        for arm in ARMS:
            row = collect(folder, arm, waiting)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= (row["closed"] != list(range(waiting)) or row["reused"] != 24 or
                       any(c-a >= run.WINDOW for a, _, c in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    if sys.argv[2] == "build":
        for name in sys.argv[3:] or ARMS:
            build(target, name)
    elif sys.argv[2] == "child":
        child(target, int(sys.argv[3]))
    elif sys.argv[2] == "capture":
        sys.exit(capture(target))
    else:
        raise ValueError(sys.argv)
