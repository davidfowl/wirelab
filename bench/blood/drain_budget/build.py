"""Try FIFO only within the seven held returns. Keep the §656 publication rule."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..drain_dispatch.group import acknowledged, change, group, prepare


def fifo(code):
    return change(code, """                    state.held_returns += 1
                    state.due.push_linear(move guest)""",
                  """                    // The held prefix is the entire stack at join.
                    // Put the new report at the bottom. Move each
                    // older one toward the pop end, preserving order.
                    for k in 0..state.held_returns {
                        std.mem.swap(mut guest, mut state.due[k])
                    }
                    state.held_returns += 1
                    state.due.push_linear(move guest)""")


def build(folder):
    binary = folder / "fifo" / "blood"
    binary.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = prepare(Path(tmp))
        room = root / "src/blood/room.blood"
        shutdown = root / "src/blood/shutdown.blood"
        room.write_text(fifo(acknowledged(group(room.read_text()))))
        shutdown.write_text(change(shutdown.read_text(), "match (pop_due(mut state))",
                                   "match (pop_ready(mut state))"))
        for p in (room, shutdown):
            print(p.name, sha256(p.read_bytes()).hexdigest(), flush=True)
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", Path(tmp)/"db", *args],
                           cwd=root/"examples/blood", check=True)
    print(binary.parent.name, sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
