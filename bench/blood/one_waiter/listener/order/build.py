"""Disposable Blood example. Keep the listener and its ordinary build intact."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ...build import seat

PIN = "3c170db656ef324c393a04fe7b9fa278273543a8"
ARMS = ("plain", "trace", "delay", "after")
change = seat.change


def instrument(root, arm):
    seat.instrument(root)
    path = root / "src/blood/room.blood"
    room = seat.with_output(path.read_text(), ["make_room", "give_up", "accept_some"])
    room = change(room, "    departures: u64 = 0,", "    departures: u64 = 0,\n    recorded: bool = false,")
    # Snapshot the first confirmed choice under the same table lock. A
    # missing or ineligible incumbent makes this witness inconclusive.
    choose = "            let found = longest(table, now, quiet)"
    room = change(room, choose, r"""            if !table.recorded {
                table.recorded = true
                std.sys.Stdio.write_out("T $now $quiet\n") ?? ()
                for i in 0..table.seats.len() {
                    if table.seats[i] is .Some(guest) && eligible_idle(guest, now, quiet) {
                        let began = guest.began
                        let since = guest.since
                        let used = guest.used
                        std.sys.Stdio.write_out("I $i $began $since $used\n") ?? ()
                    }
                }
            }
""" + choose)
    room = change(room, """    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    .None""", r"""    let began = guest.began
    let since = guest.since
    if ready_now(guest.peer) { return .Some(move guest) }
    vacate(listener, mut table, move guest)
    std.sys.Stdio.write_out("R $place $began $since\n") ?? ()
    .None""")
    path.write_text(room)
    if arm in ("delay", "after"):
        # Leave the response and retirement algorithm alone. Pause the
        # serving worker on either side of its first idle timestamp.
        path = root / "src/blood/idle.blood"
        line = "    } else if served { visit.since = std.sys.Clock.now() }"
        pause = """        if place == 64 && visit.used == 1 {
""" + seat.pause(45) + """
        }"""
        stamp = "        visit.since = std.sys.Clock.now()"
        steps = [pause, stamp] if arm == "delay" else [stamp, pause]
        code = "\n".join(["    } else if served {", *steps, "    }"])
        path.write_text(change(path.read_text(), line, code))


def build(out, arm):
    if arm not in ARMS or (out / arm).exists():
        raise ValueError(arm)
    with TemporaryDirectory() as tmp:
        root = seat.prepare(Path(tmp), "stock", PIN)
        if arm != "plain":
            instrument(root, arm)
        for command in (["check"], ["lint"], ["build", "-o", out / arm]):
            subprocess.run(["blood", "--db", Path(tmp) / "db", *command],
                           cwd=root / "examples/blood", check=True)
    print(arm, sha256((out / arm).read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[2:] or ARMS:
        build(folder, name)
