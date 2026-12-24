"""Measure the same two-response TCP exchanges used by the portable stream profile."""
import argparse
import csv
import json
from pathlib import Path
import sys
import time

from bench.library import memory, process_clock
from conformance.run import CASES, HOST, server as exchange
from tests.interop import server
from tests.library.handlers import APPS


def measure(name, case, warmup, pairs):
    omit_yield = name == "csharp-inline"
    command, port = APPS["csharp" if omit_yield else name]
    if name == "rattle":
        exe = Path(command[0])
        if exe.read_bytes() != exe.with_suffix(".verdict").read_bytes():
            raise ValueError("Rattle test executable differs from its native verdict")

    def drive(count):
        for _ in range(count):
            if list(exchange(case, (HOST, port))) != ["split at body byte 0"]:
                raise ValueError("expected one complete exchange per connection")

    args = [*command, str(port)]
    if omit_yield:
        args.append("--no-yield")
    with server(args, port) as proc:
        cpu = process_clock(proc.pid)
        drive(warmup)
        warm = memory(proc.pid, "smaps_rollup", "Rss")
        before = cpu()
        start = time.perf_counter_ns()
        drive(pairs)
        wall_ns = time.perf_counter_ns() - start
        cpu_ns = cpu() - before
        end = memory(proc.pid, "smaps_rollup", "Rss")
        high = memory(proc.pid, "status", "VmHWM")
        if proc.poll() is not None or cpu_ns <= 0:
            raise RuntimeError("server terminated or CPU clock failed")
    return dict(server=name, case=case["id"], warmup=warmup, pairs=pairs,
                wall_ns=wall_ns, cpu_ns=cpu_ns, cpu_us_per_pair=round(cpu_ns / pairs / 1000, 3),
                warm_kib=warm, end_kib=end, hwm_kib=high)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=256)
    parser.add_argument("--pairs", type=int, default=1024)
    args = parser.parse_args()
    if min(args.trials, args.warmup, args.pairs) <= 0:
        parser.error("all counts must be positive")
    cases = {c["id"]: c for c in json.loads(CASES.read_text())["cases"]}
    engines = ["csharp", "blood", "rattle", "csharp-inline"]
    writer = None
    for trial in range(1, args.trials + 1):
        for case in ("stream.fixed", "stream.chunked", "stream.tail"):
            for name in engines:
                row = dict(trial=trial, **measure(name, cases[case], args.warmup, args.pairs))
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()
        engines.append(engines.pop(0))


if __name__ == "__main__":
    main()
