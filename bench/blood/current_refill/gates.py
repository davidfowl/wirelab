"""Additional public checks on the same bounded build, without tracing."""
from hashlib import sha256
from pathlib import Path
import sys

from tests.library import idle_slots
from tests.server.admission.handover import check
from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.watch.batch.replay import sockets
from ..one_waiter.capture import burst, require
from .check_window import NATIVE


def gates(app):
    require(__debug__ and sha256(app.read_bytes()).hexdigest() == NATIVE["bounded"], "build")
    program = str(app)
    idle_slots.EXAMPLES["blood"] = ([program], idle_slots.EXAMPLES["blood"][1])
    idle_slots.check("blood")
    with listener(program) as (process, port):
        require(process.args[2:] == ["0", "8"], "use a blood directory")
        elapsed, gap = idle_slots.busy(port, 8, split=True)
        print("split", (elapsed, gap))
        require(elapsed < idle_slots.LIMIT, "split deadline")
    require(check.fault(program, 8) is None, "handover")
    print("handover complete")
    for n, q in ((24, 1), (512, 8), (512, 65)):
        row = dict(slots=n, waiting=q, **burst(app, n, q))
        print(n, q, row["closed"], row["reused"], max(c-a for a, _, c in row["stamps"])/1e6)
        sockets(row, n, q)
        require(row["reused"] == n and len(row["closed"]) == q, "extra displacement")


if __name__ == "__main__":
    gates(Path(sys.argv[1]).resolve())
