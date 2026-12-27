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
    require(len(row["pss_kib"]) == 2 and min(*row["pss_kib"], row["peak_kib"]) > 0, "missing memory")
    require(0 <= row["server_ns"] <= row["elapsed_ns"] and (not waiting or row["server_ns"] > 0), "server CPU")
    misses = [i for i, (start, _, end) in enumerate(row["stamps"]) if end - start >= WINDOW]
    try:
        sockets(row, slots, waiting)
    except ValueError as error:
        if str(error) != "admission deadline" or not misses:
            raise
        require(all(0 < begin < sent < end for begin, sent, end in row["stamps"]), "clock order")
    last = max((end for _, _, end in row["stamps"]), default=0)
    require(row["warm_ns"] + row["idle_ns"] + last < row["elapsed_ns"], "reply outside capture")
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


def repeat(file, builds):
    """A driver abort leaves complete rows only. Never turn a prefix into a pass."""
    rows = read(file)
    expected = list(schedule())
    require(len(rows) <= len(expected), "unexpected extra observation")
    failures = []
    for row, point in zip(rows, expected):
        if missed := audit(row, point, builds):
            failures.append(("deadline", point, missed))
    if len(rows) < len(expected):
        failures.append(("interrupted", expected[len(rows)]))
    return failures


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
    builds = {row["policy"]: row["sha256"] for row in rows}
    for name in ("interrupted.jsonl", "repeat.jsonl"):
        if (path / name).exists():
            for failure in repeat(path / name, builds):
                print("FAIL", name, *failure)
                failures.append(failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
