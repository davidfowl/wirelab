"""Hold all three hosts to the same client checks. Adapt only the process command."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from tests.server.admission.handover.comparison import nginx
from tests.server.admission.handover.window.watch.batch import run
from .replay import BUILDS, HERE, MS, base, require

PINS = {"shipping": "e04e5a0f8d77d4f3f9e5de9255af637d2e2d7e47fc037f090d755f368e96f2bd",
        "wake": BUILDS["wake"],
        "nginx": "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140"}


def schedule():
    for block in range(2):
        points = [(block, 8, n, "whole", name) for n in (0, 1, 8) for name in PINS]
        yield from reversed(points) if block else points


def trial(root, reference, point):
    block, slots, waiting, case, policy = point
    binary = reference if policy == "nginx" else root/policy/"examples/blood/probe"
    digest = sha256(binary.read_bytes()).hexdigest()
    require(digest == PINS[policy], "different binary")
    row = dict(block=block, slots=slots, waiting=waiting, case=case, policy=policy, sha256=digest)
    start, cpu = monotonic_ns(), process_time_ns()
    launch = run.server
    with TemporaryDirectory() as work:
        def host(args, port):
            if policy == "nginx":
                args = nginx.command(binary, Path(work), port, slots)
            return launch(args, port)

        with patch.object(run, "server", host):
            try:
                row.update(run.trial(binary, slots, waiting))
            except (ValueError, AssertionError, OSError) as error:
                row["error"] = f"{type(error).__name__}: {error}"
    row.update(client_ns=process_time_ns()-cpu, elapsed_ns=monotonic_ns()-start)
    return row


def review(path):
    failures = []
    for point, row in zip(schedule(), base.read(path), strict=True):
        require(tuple(row[k] for k in ("block", "slots", "waiting", "case", "policy")) == point,
                "changed comparison")
        missed = base.verify(row, point, PINS.copy())
        if missed:
            failures.append((point, missed))
        if "error" in row:
            print(*point, row["error"])
            continue
        stamps = row["stamps"]
        worst = max((c-a for a, _, c in stamps), default=0)
        last = max((b for _, b, _ in stamps), default=0)
        print(*point, *(round(n/MS, 3) for n in (worst, last, row["server_ns"], row["client_ns"])),
              row["closed"], row["reused"])
    return failures


if __name__ == "__main__":
    if len(sys.argv) == 3:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
        failed = False
        for test in schedule():
            row = trial(Path(sys.argv[1]), Path(sys.argv[2]), test)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= "error" in row or row["closed"] != list(range(test[2])) or row["reused"] != test[1] or any(
                end-start >= run.WINDOW for start, _, end in row["stamps"])
        sys.exit(int(failed))
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/"compare.jsonl")
    for failure in failures:
        print("FAIL", *failure)
    sys.exit(int(bool(failures)))
