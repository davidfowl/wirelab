"""Additional public checks on the same bounded build, without tracing."""
import argparse
from hashlib import sha256
from pathlib import Path

from tests.library import idle_slots
from tests.server.admission.handover import check
from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.watch.batch.replay import sockets
from ..one_waiter.capture import burst, require
from .check_window import NATIVE


INTEGRATED = "b58e77b178385fa3b5db0edeaec1bfddef70979ccb0ed8597f6cc7a96c4fb5a8"


def gates(app, *, integrated=False):
    expected = INTEGRATED if integrated else NATIVE["bounded"]
    require(__debug__ and sha256(app.read_bytes()).hexdigest() == expected, "build")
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
    require(sha256(app.read_bytes()).hexdigest() == expected, "binary changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--integrated", action="store_true", help="require the e19c5f8a example")
    args = parser.parse_args()
    gates(args.binary.resolve(), integrated=args.integrated)
