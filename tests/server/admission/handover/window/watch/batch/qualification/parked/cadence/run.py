"""Keep each newcomer connected through a full burst, then reuse every survivor."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic_ns, process_time_ns

from .... import controls
from ....replay import require
from ....run import trial, WINDOW

CASES = ((8, 0), (8, 1), (8, 6), (8, 7), (8, 8), (16, 3), (512, 65))


def schedule():
    for block, order in enumerate((("wide", "cadence"), ("cadence", "wide"))):
        for slots, waiting in CASES:
            for name in order:
                yield block, slots, waiting, name


def run(work):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1 with assertions")
    failed = False
    for block, slots, waiting, name in schedule():
        binary = work / name / "examples/blood/probe"
        digest = sha256(binary.read_bytes()).hexdigest()
        begin, client = monotonic_ns(), process_time_ns()
        row = trial(binary, slots, waiting)
        row.update(block=block, slots=slots, waiting=waiting, policy=name, sha256=digest,
                   client_ns=process_time_ns() - client, elapsed_ns=monotonic_ns() - begin)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= any(end - start >= WINDOW for start, _, end in row["stamps"])
        failed |= len(row["closed"]) != waiting
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    work = args.work.resolve()
    raise SystemExit(controls.run(work, "cadence") if args.controls else run(work))
