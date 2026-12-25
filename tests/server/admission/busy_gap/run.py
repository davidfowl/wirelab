"""Replay the #120 workload with the server on the client's CPU or a second CPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time

from tests.library import busy_progress as progress
from tests.server.admission import busy_probe
from tests.server.admission.metrics import monitor


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schedule():
    # Reverse both placements and application order on the second pass.
    cases = [(where, case) for where in ("apart", "together") for case in progress.CASES]
    for block, items in enumerate((cases, reversed(cases)), 1):
        for where, case in items:
            yield f"{block}-{where}-{case}", where, case


def capture(root, client, other):
    if time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("need the Linux monotonic clock shared with the .NET probe")
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("choose two distinct CPUs from the current affinity mask")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        hook = monitor.build(work)
        probe = busy_probe.build(work)
        app = Path(progress.COMMAND[1])
        builds = {key: [digest(path), digest(path.with_name("Http11.dll"))]
                  for key, path in (("ordinary", app), ("observed", probe))}
        (root / "builds.json").write_text(json.dumps(dict(
            client=client, other=other, builds=builds, meter=digest(hook))) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, where, case in schedule():
                split, logged = progress.CASES[case]
                print("Capturing", name, flush=True)
                start = time.process_time_ns()
                progress.workload(root / name, split=split, hook=hook,
                                  probe=probe if logged else None,
                                  server_cpu=other if where == "apart" else client)
                elapsed = time.process_time_ns() - start
                (root / name / "client.cpu").write_text(str(elapsed) + "\n")
        finally:
            os.sched_setaffinity(0, original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2, metavar=("CLIENT", "SECOND"))
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and specify --cpus only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    from tests.server.admission.busy_gap.report import replay
    replay(args.keep or args.replay)


if __name__ == "__main__":
    main()
