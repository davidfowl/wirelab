"""Repeat the mixed stop on a few CPUs shared with looping Blood and rustc builds.

Without arguments, check the archived runs. With --seconds, collect new ones.
With --control, hold writer 3's report until the paused writer has reported.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from .build_load import measure
from .capture import trial
from .probe import ROOT, build
from .replay import BODY, SECOND, ordered, require

RESULTS = Path(__file__).with_name("contended.jsonl")
LAST = "host control expected b'written 3', got b'interrupted 1'"
# CancelAfter counts coarse kernel ticks, 4 ms apart on the recorded host.
TICK_MS = 4


def check_last(row):
    """Writer 3 succeeded inside the server's grace. Its report came after 1's."""
    start, clock = row["start"], row["clock"]
    a, b, c = row["writers"]
    names, times = zip(*row["lines"])
    require(row["verdict"]["error"] == LAST, "wrong mismatch")
    require(names == ("draining", "written 2", "interrupted 1", "written 3", "stopped TimedOut 0"), "report order")
    require(a["sent"] == a["written"] == 0 and a["cancelled"] == 1, "writer 1 was paused")
    for writer in (b, c):
        require(writer["sent"] == writer["written"] == 1 and writer["cancelled"] == 0, "writer did not succeed")
        ordered(writer["transport"], writer["returning"], clock["callback"])
    ordered(clock["callback"], a["printing"], c["printing"], times[3])
    ordered(start, clock["arm"], *times)
    require(row["reads"]["3"]["bytes"] == BODY, "missing full body")
    ordered(start + SECOND, row["reads"]["3"]["eof"], times[2])


def compact(row):
    """One archived line. Keep a mismatch whole."""
    error = row["verdict"].get("error")
    seen = row.get("observation") or {}
    result = dict(cpus=row["cpus"], builds=row["builds"], error=error)
    if error is None:
        result["reader_eof_ms"] = row["verdict"]["reader_eof_ms"][1:]
    if "clock" in row:
        result["grace_ms"] = round((row["clock"]["callback"] - row["clock"]["arm"]) / 1e6, 3)
    if error and error.startswith("host control"):
        result["row"] = {k: row[k] for k in ("start", "clock", "writers", "reads", "lines", "verdict", "observation") if k in row}
    elif seen:
        result["observation"] = seen
    return result


def kind(row):
    error = row["error"]
    if error is None:
        return "passed"
    for prefix, name in (("graceful write length", "cut off"), ("readable peers", "too late"), ("host control", "report order")):
        if error.startswith(prefix):
            return name
    raise ValueError(f"unexplained failure: {error}")


def audit(rows):
    """No failure may show the server ending a response before its grace."""
    counts = {}
    for row in rows:
        name = kind(row)
        counts.setdefault((row["cpus"], row["builds"]), Counter())[name] += 1
        if "grace_ms" in row:
            require(row["grace_ms"] >= 1000 - TICK_MS, "server cancelled early")
        if name == "passed":
            require(max(row["reader_eof_ms"]) < 1000 and "grace_ms" in row, "invalid pass")
        elif name == "cut off":
            require(row["observation"]["eof_ms"] >= 1000, "response cut off inside the grace")
        elif name == "report order":
            require(row["row"]["observation"]["eof_ms"] >= 1000, "mismatch inside the grace")
            if "clock" in row["row"]:
                check_last(row["row"])
    return counts


def archived(path=RESULTS):
    return [json.loads(line) for line in path.read_text().splitlines()]


def builder(work, n, *, watch=False):
    """Loop one real compiler in its own directory and process group."""
    here = work / f"build{n}"
    if n % 2:
        for source, skip in (("src/blood", "wire"), ("tests/library/blood", "checks")):
            shutil.copytree(ROOT / source, here / source, ignore=shutil.ignore_patterns(skip, ".blood"))
        (here / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
        cwd = here / "tests/library/blood"
        # Change one source each time so that the compiler has work to do.
        command = "echo \"// $RANDOM\" >> ../../../src/blood/limits.blood; blood build -o checks"
    else:
        here.mkdir()
        cwd = ROOT / "src/rattle"
        command = ("rustc --edition=2024 -A dead_code -O --crate-type rlib --crate-name http11 "
                   f"src/lib.rs -o '{here}/http11.rlib'")
    loop = f"while {command}; do :; done; exit 1"
    if watch:
        # The shell's CPU counters omit a compiler until wait returns.
        # Expose the current child only inside this private scratch directory.
        loop = f"""trap 'wait; exit' TERM
while true; do
    {command} &
    pid=$!
    echo "$pid" > '{here}/child'
    wait "$pid" || exit 1
done"""
    return subprocess.Popen(["bash", "-c", loop], cwd=cwd,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def collect(app, work, levels, seconds):
    end, block = time.monotonic() + seconds, 0
    cpus = len(os.sched_getaffinity(0))
    while time.monotonic() < end:
        for builds in levels:
            block += 1
            home = work / f"block{block}"
            home.mkdir()
            jobs = [builder(home, n) for n in range(builds)]
            try:
                time.sleep(2 if builds else 0)
                for _ in range(5):
                    row = measure(app, True, {})
                    if any(job.poll() is not None for job in jobs):
                        raise RuntimeError("a build stopped during the trial")
                    yield compact(dict(cpus=cpus, builds=builds, **row))
            finally:
                for job in jobs:
                    os.killpg(job.pid, signal.SIGKILL)
                    job.wait()


def show(counts, out=sys.stdout):
    print("cpus builds | stops passed too-late cut-off report-order", file=out)
    for (cpus, builds), c in sorted(counts.items()):
        print(cpus, builds, "|", c.total(), c["passed"], c["too late"], c["cut off"], c["report order"], file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, help="collect for about this long")
    parser.add_argument("--builds", default="14,18", help="comma-separated number of looping builds")
    parser.add_argument("--cpus", default="0,1", help="comma-separated CPUs to share")
    parser.add_argument("--control", type=int, metavar="N", help="run N controlled schedules instead")
    args = parser.parse_args()
    if args.seconds is None and args.control is None:
        return show(audit(archived()))
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use DOTNET_PROCESSOR_COUNT=2")
    with TemporaryDirectory() as temporary:
        work = Path(temporary)
        app = build(work)
        if args.control:
            for _ in range(args.control):
                row = trial(app, "last")
                print(json.dumps(row), flush=True)
                check_last(row)
            return
        os.sched_setaffinity(0, set(map(int, args.cpus.split(","))))
        rows = []
        for row in collect(app, work, list(map(int, args.builds.split(","))), args.seconds):
            rows.append(row)
            print(json.dumps(row), flush=True)
    show(audit(rows), sys.stderr)


if __name__ == "__main__":
    main()
