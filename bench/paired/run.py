"""Run two .NET 11 servers with the same application work and process accounting."""
import argparse
import csv
from math import ceil
import multiprocessing
from pathlib import Path
import select
import subprocess
import sys
import time

from bench.library import drive, memory, PER_CONNECTION, process_clock
from comparison.boundary.run import PORTS, TIMEOUT
from conformance.run import child
from tests.interop import port_lock
from tests.library.consumers import request

BINARY = Path(__file__).parent / "bin/Release/net11.0/Paired.dll"
SERVERS = ("C#", "Kestrel")
BUILDS = ("before", "after")
SIZES = (3, 65536)
LANES = (1, 4)


def targets(before, after):
    if before is None and after is None:
        return tuple((engine, engine, BINARY) for engine in SERVERS)
    if before is None or after is None or before.resolve().parent == after.resolve().parent:
        raise ValueError("supply both --before and --after with distinct Paired.dll paths")
    for binary in (before, after):
        if not binary.is_file() or not binary.with_name("Http11.dll").is_file():
            raise ValueError(f"expected {binary} and an adjacent Http11.dll")
    # Changing the host or the GC settings would confound a library comparison.
    for suffix in (".dll", ".runtimeconfig.json", ".deps.json"):
        pair = [path.with_suffix(suffix) for path in (before, after)]
        if not all(path.is_file() for path in pair) or pair[0].read_bytes() != pair[1].read_bytes():
            raise ValueError(f"copy the same probe to both directories, including {pair[0].name}")
    # Both revisions must run the C# handler and the stricter C# wire checks.
    return tuple((label, "C#", binary) for label, binary in zip(BUILDS, (before, after)))


def init_worker(barrier):
    global ready
    ready = barrier


def lane(engine, rounds, size):
    target = b"/control/links" if size == 3 else b"/stored-body"
    regular = request(b"GET", target)
    closing = request(b"GET", target, b"Connection: close\r\n")
    payload = None if size == 3 else bytes(range(256)) * (size // 256)
    ready.wait(timeout=TIMEOUT)
    return drive(engine, rounds, regular, closing, payload)


def allocated(proc):
    proc.stdin.write(b"?")
    if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError("missing server allocation sample")
    sample = proc.stdout.read(8)
    if len(sample) != 8:
        raise RuntimeError("incomplete server allocation sample")
    return int.from_bytes(sample, "little")


def measure(pool, lanes, engine, size, warmup, rounds, binary):
    port = PORTS[engine]
    command = ["dotnet", str(binary), engine, str(port), str(size)]

    def run(count):
        return pool.starmap(lane, [(engine, count // lanes, size)] * lanes, chunksize=1)

    with port_lock(port), child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                bufsize=0) as proc, proc.stdin:
        allocated(proc)  # Confirms readiness and warms the counter channel.
        clock = process_clock(proc.pid)
        run(warmup)
        before = allocated(proc)
        cpu = clock()
        start = time.perf_counter_ns()
        batches = run(rounds)
        wall = time.perf_counter_ns() - start
        cpu = clock() - cpu
        total = allocated(proc) - before
        peak = max(memory(proc.pid, "status", "VmHWM"), memory(proc.pid, "smaps_rollup", "Rss"))
    times = sorted(t for batch in batches for t in batch)
    n = rounds * PER_CONNECTION
    if len(times) != n or min(cpu, total, wall, peak) <= 0:
        raise ValueError("invalid server sample")
    return dict(requests=n, cpu_ns=cpu, allocated_bytes=total, wall_ns=wall, peak_kib=peak,
                p50_ns=times[ceil(.50*n)-1], p99_ns=times[ceil(.99*n)-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warmup", type=int, default=16, help="warmup connections across all lanes")
    parser.add_argument("--rounds", type=int, default=64, help="measured connections across all lanes")
    parser.add_argument("--trials", type=int, default=4, help="pairs per workload")
    parser.add_argument("--before", type=Path, help="baseline Paired.dll for a C# revision comparison")
    parser.add_argument("--after", type=Path, help="revised Paired.dll for a C# revision comparison")
    args = parser.parse_args()
    try:
        runs = targets(args.before, args.after)
    except ValueError as error:
        parser.error(str(error))
    if not __debug__ or args.trials <= 0 or args.trials % 2:
        parser.error("use a positive even number of trials and run without -O")
    if any(n <= 0 or n % max(LANES) for n in (args.warmup, args.rounds)):
        parser.error("warmup and rounds must be positive multiples of four")
    context = multiprocessing.get_context("spawn")
    writer = None
    for lanes in LANES:
        with context.Pool(lanes, init_worker, (context.Barrier(lanes),)) as pool:
            for size in SIZES:
                for trial in range(1, args.trials + 1):
                    for label, engine, binary in (runs if trial % 2 else runs[::-1]):
                        metrics = measure(pool, lanes, engine, size, args.warmup, args.rounds, binary)
                        row = dict(lanes=lanes, body_bytes=size, trial=trial, server=label,
                                   warmup=args.warmup*PER_CONNECTION, **metrics)
                        if writer is None:
                            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                        sys.stdout.flush()


if __name__ == "__main__":
    main()
