"""Run the #303 single-waiter regression against any native Blood hello executable."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from tests.server.admission.handover.window.watch.batch.replay import sockets
from .capture import burst, require


def surplus(row):
    # Retain all original timing, ordering and reuse requirements. The extra
    # #303 criterion is deliberately stricter than the general 1/8 allowance.
    sockets(row, 24, 1)
    return len(row["closed"]) - 1


def check(binary):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    digest = sha256(binary.read_bytes()).hexdigest()
    row = dict(sha256=digest, slots=24, waiting=1, **burst(binary, 24, 1))
    print(json.dumps(row, separators=(",", ":")), flush=True)
    require(digest == sha256(binary.read_bytes()).hexdigest(), "binary changed")
    if extra := surplus(row):
        print(f"One waiter displaced {1+extra} owners", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1]).resolve()))
