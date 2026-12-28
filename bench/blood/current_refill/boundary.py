"""The 100-request clock and the two previous default-capacity misses."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from tests.library import idle_slots
from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.watch.batch.replay import sockets

from .capture import ARMS, burst, capture


def boundary(binary, waiting):
    if waiting:
        return burst(binary, 512, waiting)
    with listener(str(binary)) as (process, port):
        capture.require(process.args[2:] == ["0", "8"], "put executables in a blood directory")
        elapsed, served = idle_slots.early(port, 8)
        return dict(seconds_after_share=elapsed, first_close=served)


def check(row):
    if row["waiting"]:
        sockets(row, 512, row["waiting"])
        capture.require(len(row["closed"]) == row["waiting"] and row["reused"] == 512,
                        "extra displacement")
    else:
        capture.require(row["first_close"] >= idle_slots.SHARE and
                        row["seconds_after_share"] < idle_slots.LIMIT, "early sender")


CASES = [(name, None) for name in ARMS] + [("refill", n) for n in (8, 65)]

if __name__ == "__main__":
    cpus = {0, 1}
    capture.require(__debug__ and os.sched_getaffinity(0) == cpus, "use CPUs 0 and 1")
    failed = False
    for name, waiting in CASES:
        os.sched_setaffinity(0, cpus)
        binary = Path(sys.argv[1]).resolve()/name
        row = dict(arm=name, sha256=sha256(binary.read_bytes()).hexdigest(), waiting=waiting,
                   slots=512 if waiting else 8)
        try:
            row.update(boundary(binary, waiting))
            check(row)
        except (AssertionError, ValueError, OSError) as error:
            row["error"] = repr(error)
            failed = True
        print(json.dumps(row, separators=(",", ":")), flush=True)
    sys.exit(int(failed))
