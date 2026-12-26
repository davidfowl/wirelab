"""Follow one ordinary process for twelve small rounds, retaining the original first three."""
import argparse
import csv
from pathlib import Path

from bench.soak import run
from ..burst.measure import trial
from ..burst.replay import verify
from ..report import read, require
from .measure import CASES, ClientClock

PLAN = {"echo": (CASES["echo"][0], 12, CASES["echo"][2])}


def measure(binary, folder):
    folder.mkdir()
    run.SERVERS["Rattle"] = [str(binary)]
    digest = run.require_native()
    with (folder / "samples.csv").open("x") as stream:
        writer = None

        def save(row):
            nonlocal writer
            sample = dict(work="echo", start=0, build="baseline", **row)
            if writer is None:
                writer = csv.DictWriter(stream, sample, lineterminator="\n")
                writer.writeheader()
            writer.writerow(sample)
            stream.flush()

        cpu, misses, over = trial("echo", save, PLAN["echo"], ClientClock(False))
    require(run.require_native() == digest, "binary changed")
    with (folder / "attempts.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("work", "start", "build", "sha256", "process_cpu_us", "misses", "over_peak"))
        writer.writerow(("echo", 0, "baseline", digest, cpu, len(misses), int(over)))
    print(misses, "over peak", over)
    return int(bool(misses) or over)


def replay(folder, baseline):
    attempt, = read(folder, "attempts.csv")
    rows = list(read(folder, "samples.csv"))
    require((attempt["work"], attempt["start"], attempt["build"], attempt["sha256"])
            == ("echo", 0, "baseline", baseline), "ordinary binary")
    record = verify(rows, attempt, work_plan=PLAN, sampled=False)
    require(all({"driver_ns", "queued_ns"} <= r.keys() for r in rows), "scheduler")
    quiet = [r["quiet_kib"] for r in rows]
    return dict(quiet=quiet, first_three=round(100 * (max(quiet[1:3]) / quiet[0] - 1), 1),
                halves=record["growth"], misses=record["misses"], over=record["over"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="comparison folder with plain and sampled records")
    parser.add_argument("--run", type=Path, help="ordinary binary for a fresh twelve-round run")
    args = parser.parse_args()
    original = {a["sha256"] for a in read(args.folder / "plain", "attempts.csv") if a["build"] == "baseline"}
    digest, = original
    destination = args.folder / "longer"
    status = 0
    if args.run:
        run.SERVERS["Rattle"] = [str(args.run)]
        require(run.require_native() == digest, "ordinary binary")
        status = measure(args.run, destination)
    print(replay(destination, digest))
    raise SystemExit(status)
