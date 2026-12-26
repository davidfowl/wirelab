"""Measure one Rust compatibility workload per process using Linux child CPU."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import resource
from statistics import median
import subprocess
import tempfile

from run import build, CASES


def usage():
    # No other children run during a timed pair.
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((r.ru_utime + r.ru_stime) * 1_000_000)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("csv", type=Path)
    cli.add_argument("--cpu", type=int, required=True)
    args = cli.parse_args()
    os.sched_setaffinity(0, {args.cpu})
    with tempfile.TemporaryDirectory() as tmp:
        builds = []
        for arm, source in (("before", args.before), ("after", args.after)):
            exe = build(source, Path(tmp) / arm, arm == "before", compat=True, select_case=True)
            builds.append((arm, exe, hashlib.sha256(exe.read_bytes()).hexdigest()))
        with args.csv.open("x") as out:
            rows = csv.writer(out, lineterminator="\n")
            rows.writerow(["mode", "cpu", "pair", "case", "arm", "sha256", "count", "cpu_us", "elapsed_ns"])
            for case in CASES:
                count = 8192 if case == "sixteen" else 65536
                times = {}
                for pair in range(8):
                    for arm, exe, digest in builds:
                        start = usage()
                        data = subprocess.check_output([exe, str(count), case], text=True, timeout=120)
                        cpu = usage() - start
                        name, n, elapsed = data.split()
                        if name != case or int(n) != count or int(elapsed) <= 0 or cpu <= 0:
                            raise ValueError(data)
                        rows.writerow(["rustc-compat", args.cpu, pair, case, arm, digest, n, cpu, elapsed])
                        times[pair, arm] = cpu * 1000 / count, int(elapsed) / count
                    builds.reverse()
                    out.flush()
                for i, label in enumerate(("cpu", "elapsed")):
                    a, b = ([times[k, arm][i] for k in range(8)] for arm in ("before", "after"))
                    delta = [y-x for x, y in zip(a, b)]
                    print(case, label, round(median(a)), round(median(b)), round(median(delta)),
                          sum(d < 0 for d in delta), flush=True)


if __name__ == "__main__":
    main()
