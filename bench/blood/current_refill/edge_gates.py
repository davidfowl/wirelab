"""Check the exact 925 ms build. Keep independent tests running after a miss."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sys

from .edge import PINS
from .notice import RENEW
from .switch_build import PLAIN
from .gates import burst, check, idle_slots, listener, require, sockets


def gates(app):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    digest = {**RENEW, **PLAIN}.get(app.name, PINS["edge"])
    require(sha256(app.read_bytes()).hexdigest() == digest, "wrong executable")
    program = str(app)
    failed = []

    @contextmanager
    def test(name):
        try:
            yield
        except (AssertionError, ValueError, OSError) as error:
            print("FAIL", name, repr(error))
            failed.append(name)

    print("Blood", digest)
    with test("idle"):
        idle_slots.EXAMPLES["blood"] = ([program], idle_slots.EXAMPLES["blood"][1])
        idle_slots.check("blood")
    with test("split"), listener(program) as (process, port):
        require(process.args[2:] == ["0", "8"], "wrong capacity")
        elapsed, gap = idle_slots.busy(port, 8, split=True)
        print("split", elapsed * 1000, gap)
        require(elapsed < idle_slots.LIMIT, "split deadline")
    with test("handover"):
        require(check.fault(program, 8) is None, "handover")
        print("handover complete")
    for n, q in ((8, 7), (8, 8), (24, 1), (512, 8), (512, 65)):
        with test((n, q)):
            row = dict(slots=n, waiting=q, **burst(app, n, q))
            print(n, q, row["closed"], row["reused"], max(c-a for a, _, c in row["stamps"])/1e6)
            sockets(row, n, q)
            require(row["reused"] == n and row["closed"] == list(range(q)), "displacement")
    require(sha256(app.read_bytes()).hexdigest() == digest, "binary changed")
    print("failed", failed)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(gates(Path(sys.argv[1]).resolve()))
