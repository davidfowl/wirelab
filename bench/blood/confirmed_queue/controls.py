"""Run and replay the Blood displacement and handover controls for one build."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from tests.server.admission.handover import check
from tests.server.admission.handover.window.watch.batch.replay import sockets
from ..one_waiter.capture import burst, require

# Same workloads as handover.check.fault. Keep all phases even on a miss.
CASES = {
    "idle": dict(slots=24, waiting=0),
    "one": dict(slots=24, waiting=1),
    "crowded": dict(clients=16, seconds=3, slow=.05, seed=1, batch=1),
    "full": dict(clients=8, seconds=1.5, slow=0, seed=2, batch=1),
    "paired": dict(clients=16, seconds=1.5, slow=.05, seed=3, batch=2),
}


def replay(rows, expected_digest):
    require(re.fullmatch("[0-9a-f]{64}", expected_digest), "expected build SHA-256")
    for row, (phase, workload) in zip(rows, CASES.items(), strict=True):
        require(row["sha256"] == expected_digest, "different binary")
        require(row["phase"] == phase and row["workload"] == workload, "wrong phase or workload")
        require("error" not in row, f"{phase} incomplete")
        obs = row["observed"]
        if "waiting" in workload:
            sockets(obs, **workload)
            require(obs["reused"] == 24 and obs["client_ns"] > 0, f"{phase} excess loss or missing clock")
            continue
        require(all(obs[k] == workload[k] for k in ("clients", "slow", "seed")), "wrong observation")
        lo, hi, others = obs["least"], obs["most"], obs["clients"] - 1
        require(0 < lo <= hi and hi + others*lo <= obs["replies"] <= lo + others*hi, "missing progress")
        require((obs["shortest_ms"] is None) == (obs["announced"] == 0), "announcement age")
        problem = check.violation(phase, obs)
        require(not problem, f"{phase} {problem}")
        require(all(obs[k] == 0 for k in ("lost", "lost_new", "noticed", "cut")), f"{phase} loss")


def capture(binary):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    digest = sha256(binary.read_bytes()).hexdigest()
    rows = []
    with TemporaryDirectory() as tmp:
        # The handover launcher infers its eight-slot arguments from this name.
        program = Path(tmp)/"blood"
        program.symlink_to(binary.resolve())
        for phase, workload in CASES.items():
            os.sched_setaffinity(0, {0, 1})
            row = dict(sha256=digest, phase=phase, workload=workload)
            try:
                if "waiting" in workload:
                    row["observed"] = dict(workload, **burst(binary, **workload))
                else:
                    row["observed"] = check.trial(str(program), **workload)
            except (OSError, AssertionError, ValueError, RuntimeError) as error:
                row["error"] = type(error).__name__
            require(sha256(binary.read_bytes()).hexdigest() == digest, "changed listener")
            print(json.dumps(row, separators=(",", ":")), flush=True)
            rows.append(row)
    replay(rows, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("capture").add_argument("binary", type=Path)
    offline = modes.add_parser("replay")
    offline.add_argument("file", type=Path)
    offline.add_argument("sha256")
    args = parser.parse_args()
    try:
        if args.mode == "capture":
            capture(args.binary.resolve())
        else:
            with args.file.open() as source:
                replay(map(json.loads, source), args.sha256)
    except (KeyError, TypeError, ValueError) as error:
        sys.exit(f"Control failed: {error}")
