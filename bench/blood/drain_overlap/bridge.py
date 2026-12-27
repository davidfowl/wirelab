"""Compare the installed helper with Lean, then exercise two timing mistakes."""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import LEAD, amend, configure, prepare


def ordered(text, *parts):
    for word in parts:
        text = text[text.index(word)+len(word):]


def main():
    cases = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                     Path(__file__).with_name("Lead.lean")], text=True).splitlines()
    if len(cases) != 20:
        raise ValueError("clock samples")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = prepare(root)
        configure(src, "fence")
        wire = src/"src/blood"
        room, shutdown = amend((wire/"room.blood").read_text(), (wire/"shutdown.blood").read_text(), LEAD)
        print("candidate", *(sha256(x.encode()).hexdigest() for x in (room, shutdown)))
        start = room.index("priv fn lead_end(")
        helper = room[start:room.index("\n}", start)+2]
        ordered(room[start:], "priv fn join_group(", "table.seats[publishing] is .None",
                "let held = listener.claim.load", "drain_end(listener, held)")
        ordered(room, "let pending = now < state.publish_until", "table.seats[state.publishing]",
                "let drain = drain_end", "state.release_one = true")
        ordered(shutdown, "let ordinary = state.held_returns == 0", "pop_ready(",
                "state.publish_until = lead_end(now, guest.until)", "set_aside(listener, move state")
        constant = "priv const CROWD_INTERVAL_NS: u64 = 100000000"
        if constant not in (wire/"idle.blood").read_text().splitlines():
            raise ValueError("interval")
        lines = ["namespace wire", constant, helper,
                 helper.replace("lead_end", "expired").replace("return 0", "return original"),
                 helper.replace("lead_end", "uncapped").replace("now + CROWD_INTERVAL_NS", "original"),
                 'test "first publication deadline" {']
        expired = uncapped = 0
        for row in cases:
            now, original, expected = map(int, row.split())
            stale = original if original <= now else expected
            long = original if now < original else 0
            expired += stale != expected
            uncapped += long != expected
            for name, value in (("lead_end", expected), ("expired", stale), ("uncapped", long)):
                lines.append(f"    assert {name}({now}, {original}) == {value}")
        if not expired or not uncapped:
            raise ValueError("insensitive controls")
        unit = root/"unit"
        unit.mkdir()
        (unit/"package.blood").write_bytes((wire/"package.blood").read_bytes())
        (unit/"test.blood").write_text("\n".join([*lines, "}", ""]))
        subprocess.run(["blood", "--db", root/"db", "test", "--engine", "native", "--release"],
                       cwd=unit, check=True)
    print(len(cases), "matched, controls differed at", expired, uncapped)


if __name__ == "__main__":
    main()
