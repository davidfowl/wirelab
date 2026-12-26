"""Compare checked synchronous uploads. Start the process clock after warmup."""
import csv
import os
from pathlib import Path
import subprocess
import sys

from bench.library import process_clock
from bench.representations.lifetime.run import ORDERS

CASES = ("fixed3", "fixed4096", "chunked3", "chunked4096", "many128", "split3")


def sample(dll, case, n):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="1", DOTNET_TieredCompilation="0")
    with subprocess.Popen(["dotnet", dll, case, str(n)], env=env, text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            if proc.stdout.readline().strip() != "ready":
                raise ValueError("missing warmup")
            clock = process_clock(proc.pid)
            start = clock()
            print("start", file=proc.stdin, flush=True)
            signal = proc.stdout.readline()
            cpu = clock() - start
            if signal.strip() != "done" or cpu <= 0:
                raise ValueError("missing completion")
            print("report", file=proc.stdin, flush=True)
            name, count, allocated, wall = proc.stdout.readline().strip().split(",")
            if name != case or int(count) != n or int(wall) <= 0 or int(allocated) < 0 or proc.wait() != 0:
                raise ValueError("bad result")
            return cpu, int(wall), int(allocated)
        finally:
            if proc.poll() is None:
                proc.kill()


def collect(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("round,order,case,build,n,cpu_ns,wall_ns,allocated_bytes".split(","))
    for i, order in enumerate(ORDERS):
        for case in CASES[i:] + CASES[:i]:
            count = 4096 if case == "many128" else 16384
            for j, build in enumerate(order):
                path = root / ("before" if build == "copy" else build) / "Example.dll"
                writer.writerow([i, j, case, build, count, *sample(path, case, count)])
                sys.stdout.flush()


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
