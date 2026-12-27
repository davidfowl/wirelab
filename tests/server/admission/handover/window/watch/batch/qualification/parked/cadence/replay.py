"""Apply the original socket and admission checks to both native executables."""
from pathlib import Path
import sys

from .... import controls
from ....replay import check_run, passed, read, require, sockets
from ....run import WINDOW
from .run import schedule

HERE = Path(__file__).parent


def audit(row, point, builds):
    block, slots, waiting, policy = point
    require((row["block"], row["policy"]) == (block, policy), "launch order")
    digest = row["sha256"]
    require(len(bytes.fromhex(digest)) == 32 and builds.setdefault(policy, digest) == digest, "changed binary")
    require(row["closed"] == list(range(waiting)), "wrong displacement")
    require(row["reused"] == slots, "missing survivor or newcomer")
    require(0 < row["client_ns"] <= row["elapsed_ns"], "client CPU")
    require(min(*row["pss_kib"], row["peak_kib"]) > 0 and row["server_ns"] >= 0, "missing cost")
    misses = [i for i, (start, _, end) in enumerate(row["stamps"]) if end - start >= WINDOW]
    try:
        sockets(row, slots, waiting)
    except ValueError as error:
        if str(error) != "admission deadline" or not misses:
            raise
        require(all(0 < begin < sent < end for begin, sent, end in row["stamps"]), "clock order")
    return misses


def review(path):
    builds, failures = {}, []
    bursts = read(path / "bursts.jsonl")
    for row, point in zip(bursts, schedule(), strict=True):
        if missed := audit(row, point, builds):
            failures.append(("deadline", point, missed))
    require(len(set(builds.values())) == 2, "identical binaries")
    checks = read(path / "controls.jsonl")
    for row, point in zip(checks, controls.schedule("cadence"), strict=True):
        check_run(row, point, builds)
        if not passed(row["case"], row):
            failures.append(("control", point))
    return bursts, checks, failures


def report(path):
    rows, checks, failures = review(path)
    for block in (0, 1):
        for policy in ("wide", "cadence"):
            group = [r for r in rows if (r["block"], r["policy"]) == (block, policy)]
            maxima = [max([0, *(end - start for start, _, end in r["stamps"])]) / 1e6 for r in group]
            print(block, policy, "worst ms", maxima, "server ms", sum(r["server_ns"] for r in group) / 1e6,
                  "client ms", sum(r["client_ns"] for r in group) / 1e6, "max PSS KiB",
                  max(max(r["pss_kib"]) for r in group), "peak RSS KiB", max(r["peak_kib"] for r in group))
    print(len(checks), "controls")
    for failure in failures:
        print("FAIL", *failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
