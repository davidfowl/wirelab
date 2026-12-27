"""Exercise the existing crowded workload for 320 replies per client."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from .....clock.replay import require
from ....gap.identity import cost
from .run import ORDER


def main(work):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin to 0,1")
    os.sched_setaffinity(0, {0})
    failed = False
    for i, policy in enumerate(ORDER):
        binary = work / policy / "examples/blood/probe"
        seed = i // 2 + 1
        row = cost.run(binary, seed, server_cpu=1)
        row.update(policy=policy, seed=seed, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= row["error"] is not None
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
