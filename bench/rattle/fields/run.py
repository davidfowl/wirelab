"""Alternate native Rattle server builds on the same in-memory exchanges."""
import argparse
import csv
import hashlib
import io
import os
from pathlib import Path
from statistics import median
import subprocess
import tempfile
import time

CASES = sum(1 + 256 * n for n in [*range(66), *range(127, 146)])
CASES += len(range(4095, 4112)) * (1 + 256 * (16 + 31))
FIXED_BYTES = len(b"HTTP/1.1 200 OK\r\nDate: ") + 29 + len(b"\r\nX: \r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
WIDTHS = [0, 3, 8, 15, 16, 25, 32, 64, 128, 1024, 2048, 4095, 4096, 4097, 8189]


def run(path, count):
    # wait4 reports the launched process's CPU and Linux high-water RSS.
    # The transport is entirely in memory. Only the final counters go here.
    with tempfile.TemporaryFile() as output, subprocess.Popen([path, str(count)], stdout=output) as child:
        deadline = time.monotonic() + 120
        while True:
            pid, status, usage = os.wait4(child.pid, os.WNOHANG)
            if pid:
                child.returncode = os.waitstatus_to_exitcode(status)
                if child.returncode:
                    raise subprocess.CalledProcessError(child.returncode, child.args)
                break
            if time.monotonic() >= deadline:
                child.kill()
                raise TimeoutError(f"{path} did not finish")
            time.sleep(.01)
        output.seek(0)
        return output.read().decode(), round((usage.ru_utime + usage.ru_stime) * 1e6), usage.ru_maxrss


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=8)
    parser.add_argument("--count", type=int, default=8192)
    args = parser.parse_args()
    if min(args.count, args.pairs) < 1:
        parser.error("positive counts required")
    args.output.mkdir()
    builds = []
    for label, path in (("before", args.before.resolve()), ("after", args.after.resolve())):
        image = path.read_bytes()
        if image != path.with_suffix(".verdict").read_bytes():
            raise ValueError(f"{path} differs from its verdict")
        report, _, _ = run(path, 0)
        if report != f"{CASES} response field checks passed\n":
            raise ValueError(f"{path} expected {CASES} cases, got {report!r}")
        print(label, report.strip(), flush=True)
        builds.append((label, path, hashlib.sha256(image).hexdigest()))
    if builds[0][2] == builds[1][2]:
        raise ValueError("before and after binaries are identical")
    times = {width: [] for width in WIDTHS}
    with (args.output / "process.csv").open("w") as totals, (args.output / "fields.csv").open("w") as fields:
        processes, samples = csv.writer(totals, lineterminator="\n"), csv.writer(fields, lineterminator="\n")
        processes.writerow(["pair", "build", "sha256", "cpu_us", "peak_kib"])
        samples.writerow(["pair", "build", "width", "count", "response_bytes", "elapsed_ns"])
        for pair in range(1, args.pairs + 1):
            result = {}
            for label, path, sha in builds:
                data, cpu, peak = run(path, args.count)
                rows = list(csv.DictReader(io.StringIO(data)))
                if [int(r["width"]) for r in rows] != WIDTHS:
                    raise ValueError("Missing or unordered workload")
                processes.writerow([pair, label, sha, cpu, peak])
                for row in rows:
                    n, size, ns = int(row["width"]), int(row["response_bytes"]), int(row["elapsed_ns"])
                    if int(row["count"]) != args.count or ns <= 0 or size != n + FIXED_BYTES:
                        raise ValueError(f"Unexpected counters {row}")
                    samples.writerow([pair, label, n, args.count, size, ns])
                    result[label, n] = ns / args.count
            for n in WIDTHS:
                times[n].append((result["before", n], result["after", n]))
            builds.reverse()
    print("bytes  before ns  after ns  paired change ns   min delta   max delta  faster pairs")
    for width, rows in times.items():
        a, b = zip(*rows)
        change = [y - x for x, y in rows]
        print(f"{width:5} {median(a):10.1f} {median(b):9.1f} "
              f"{median(change):17.1f} {min(change):11.1f} {max(change):11.1f} "
              f"{sum(delta < 0 for delta in change):4}/{args.pairs}")


if __name__ == "__main__":
    main()
