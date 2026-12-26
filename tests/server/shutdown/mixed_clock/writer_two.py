"""Keep the original mixed-stop verdict and both sides of the clock (#235)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
import time

from .build_load import measure
from .contended import builder
from .probe import build

LEVELS = (0, 8, 12, 16, 0)
FOLLOWUP = (0, 16, 18, 0)
REPEATS = 5


def live_compilers(jobs, home):
    """Sample direct children of the build loops. Never archive process IDs."""
    samples = {}
    for key, job in jobs.items():
        p = job.pid
        children = Path(home) / f"build{key}" / "child"
        if not children.exists():
            continue
        for child in children.read_text().split():
            try:
                stat = Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()
            except FileNotFoundError:
                continue
            if int(stat[1]) == p:
                samples[key] = (child, int(stat[19]), int(stat[11]) + int(stat[12]))
    return samples


def progress(before, after):
    # Count only a child with the same PID and start tick throughout.
    # Completed or replaced compilers contribute zero to this lower bound.
    return {k: after[k][2] - v[2] for k, v in before.items()
            if k in after and v[:2] == after[k][:2]}


def collect(app, work, cpu, followup):
    os.sched_setaffinity(0, {cpu})
    digest = hashlib.sha256(app.read_bytes()).hexdigest()
    for block, count in enumerate(FOLLOWUP if followup else LEVELS):
        with TemporaryDirectory(dir=work) as home:
            jobs = {}
            try:
                for i in range(count):
                    jobs[str(i)] = builder(Path(home), i, watch=followup)
                if jobs:
                    time.sleep(2)
                for index in range(REPEATS):
                    if followup:
                        before = live_compilers(jobs, home)
                    row = measure(app, True, jobs)
                    if followup:
                        row["compiler_ticks"] = progress(before, live_compilers(jobs, home))
                    yield dict(block=block, index=index, builds=count, sha256=digest, **row)
                    if None in row["before"].values() or None in row["after"].values():
                        raise RuntimeError("compiler load ended during a trial")
            finally:
                for job in jobs.values():
                    try:
                        os.killpg(job.pid, signal.SIGTERM if followup else signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    job.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, required=True)
    parser.add_argument("--followup", action="store_true", help="measure active compiler CPU at higher contention")
    args = parser.parse_args()
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use DOTNET_PROCESSOR_COUNT=2")
    failed = False
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        for result in collect(build(folder), folder, args.cpu, args.followup):
            print(json.dumps(result, separators=(",", ":")), flush=True)
            error = result["verdict"].get("error")
            failed |= error is not None
            print(result["builds"], result["index"], error or "passed", "clock" in result, file=sys.stderr)
    raise SystemExit(int(failed))
