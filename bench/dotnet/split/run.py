"""Balanced launches of the existing BenchmarkDotNet driver on Linux."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


DRIVER = "Http11.Benchmarks.dll"
WARMUP, ACTUAL, INVOCATIONS = 4, 6, 512
REQUESTS = INVOCATIONS * 64
BUILDS = ("scalar", "span")
MODES = ("default", "disabled")
SPLIT_CASES = ("links", "split")
FIELD_CASES = ("chunked", "host")


def schedule(control=False):
    for pair in range(1, 3 if control else 9):
        for mode in MODES if pair % 4 in (1, 2) else MODES[::-1]:
            for build in BUILDS if pair % 2 else BUILDS[::-1]:
                yield pair, mode, build


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cpu(pid):
    # Linux proc(5) fields 14 and 15 aggregate user and system ticks for
    # the whole process, including GC and background compilation.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def throttled():
    fields = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    return int(fields["nr_throttled"])


def launch(output, pair, mode, build, cases=SPLIT_CASES):
    directory = output / f"{pair}-{mode}-{build}"
    directory.mkdir()
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="2")
    for name in ("DOTNET_TieredCompilation", "COMPlus_TieredCompilation"):
        env.pop(name, None)
    if mode == "disabled":
        env["DOTNET_TieredCompilation"] = "0"
    args = ["dotnet", str(Path(build) / DRIVER), "--inProcess",
            "--filter", *(f"*{case}*" for case in cases), "--invocationCount", str(INVOCATIONS),
            "--warmupCount", str(WARMUP), "--iterationCount", str(ACTUAL),
            "--outliers", "DontRemove", "--exporters", "json", "--artifacts", str(directory)]
    intervals = {}
    with (directory / "run.log").open("w") as log, subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True) as p:
        for line in p.stdout:
            if line.startswith("// Benchmark:"):
                name = re.search(r"Workload=(\w+)", line)[1]
            elif re.match(rf"WorkloadWarmup\s+{WARMUP}:", line):
                start = cpu(p.pid), time.monotonic_ns(), throttled()
            elif re.match(rf"WorkloadActual\s+{ACTUAL}:", line):
                intervals[name] = (cpu(p.pid) - start[0], time.monotonic_ns() - start[1],
                                   throttled() - start[2])
            log.write(line)
        if p.wait():
            raise RuntimeError(f"failed launch in {directory}")
    report, = (directory / "results").glob("*-compressed.json")
    data = json.loads(report.read_text())
    rows = []
    for b in data["Benchmarks"]:
        name = b["Parameters"].split("=")[1]
        ticks, observed, stalls = intervals[name]
        actual = [m for m in b["Measurements"] if m["IterationStage"] == "Actual"
                  and m["IterationMode"] == "Workload"]
        elapsed = [m["Nanoseconds"] for m in actual]
        if (len(actual) != ACTUAL or any(m["Operations"] != REQUESTS for m in actual)
                or min(elapsed) <= 0 or ticks <= 0 or b["Memory"]["TotalOperations"] != REQUESTS):
            raise ValueError(f"incomplete sample in {directory}")
        rows.append([pair, mode, build, name, b["Memory"]["BytesAllocatedPerOperation"],
                     ticks, os.sysconf("SC_CLK_TCK"), observed, stalls, *elapsed])
    if tuple(r[3] for r in rows) != cases:
        raise ValueError(f"missing, reordered or duplicate workloads in {directory}")
    return rows


def main(output, control, cases=SPLIT_CASES):
    if len(os.sched_getaffinity(0)) != 1:
        raise ValueError("pin the runner to one CPU")
    for name in (DRIVER, "Http11.dll"):
        hashes = [sha(Path(build) / name) for build in BUILDS]
        print(name, *hashes, file=sys.stderr)
        if (hashes[0] == hashes[1]) != (name == DRIVER):
            raise ValueError("need matching benchmark drivers and distinct server assemblies")
    output.mkdir()
    with (output / "runs.csv").open("x") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["pair", "tiering", "build", "case", "bytes", "cpu_ticks", "hz",
                    "observer_ns", "throttles", *(f"ns{i+1}" for i in range(ACTUAL))])
        for pair, mode, build in schedule(control):
            print(time.strftime("%H:%M:%S"), pair, mode, build, flush=True)
            w.writerows(launch(output, pair, mode, build, cases))
            f.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--control", action="store_true", help="one additional ABBA cycle per mode")
    parser.add_argument("--fields", action="store_true", help="repeat the chunked and Host-only field benchmarks")
    args = parser.parse_args()
    main(args.output, args.control, FIELD_CASES if args.fields else SPLIT_CASES)
