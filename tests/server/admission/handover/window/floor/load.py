"""Compare two ordinary listeners with separate CPUs and identical client seeds."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

from ...clock.replay import require
from ..gap.identity import cost

COUNT = cost.COUNT * 3
LIMIT = cost.LIMIT * 3
ORDER = ("current", "floor", "floor", "current")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(__debug__ and len(cpus) == 2, "need two CPUs and assertions")
    os.sched_setaffinity(0, {cpus[0]})
    failed = False
    # Use the same seed even on reversal. Each client has its own RNG.
    for policy in ORDER:
        binary = args.work.resolve() / policy / "plain/examples/blood/probe"
        result = cost.run(binary, 1, count=COUNT, limit=LIMIT, server_cpu=cpus[1])
        result.update(cpus=cpus, sha256=sha256(binary.read_bytes()).hexdigest(), seed=1, policy=policy)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= result["error"] is not None
    raise SystemExit(int(failed))
