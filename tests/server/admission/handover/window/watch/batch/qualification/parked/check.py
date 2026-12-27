"""Check ordinary Blood example bursts and eight-place controls on one binary."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

from ... import controls, run
from ...replay import check_run, passed, read, require, sockets

HERE = Path(__file__).parent


def capture(binary, dest):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    with (dest / "bursts.jsonl").open("x") as stream:
        for slots, waiting in run.CASES:
            row = dict(slots=slots, waiting=waiting, sha256=sha256(binary.read_bytes()).hexdigest(),
                       **run.trial(binary, slots, waiting))
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)


def review(path):
    failures, builds = [], {}
    checks = read(path / "wide-controls.jsonl")
    for row, point in zip(checks, controls.schedule("wide"), strict=True):
        try:
            check_run(row, point, builds)
        except ValueError as error:
            if str(error) != "missing or unordered clock":
                raise
            failures.append((point, str(error)))
        if not passed(row["case"], row):
            failures.append((point, row["error"]))
    for name in ("bursts-aborted", "bursts"):
        if name == "bursts-aborted" and not (path / "bursts-aborted.jsonl").exists():
            continue
        bursts = read(path / f"{name}.jsonl")
        cases = run.CASES[:5] if name == "bursts-aborted" else run.CASES
        if name == "bursts-aborted":
            failures.append((name, "incomplete schedule"))
        for row, (slots, waiting) in zip(bursts, cases, strict=True):
            require(row["sha256"] == builds["wide"], "changed build")
            require(len(row["closed"]) == waiting, "excess retirements")
            try:
                sockets(row, slots, waiting)
            except ValueError as error:
                if str(error) != "admission deadline":
                    raise
                failures.append(((name, slots, waiting), str(error)))
        intervals = [end - start for row in bursts for start, _, end in row["stamps"]]
        print(name, len(bursts), "bursts,", len(intervals),
              "arrivals, slowest complete reply", max(intervals) / 1e6, "ms")
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=HERE)
    parser.add_argument("--capture", type=Path, metavar="BINARY")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, args.path)
    failures = review(args.path)
    for item in failures:
        print("FAIL", *item)
    raise SystemExit(int(bool(failures)))
