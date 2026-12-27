"""Measure production CPU windows or collect separate software stack profiles."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import select
import subprocess
import tempfile

from bench.blood.syscalls.run import CASES_TO_TRACE, ENGINES
from bench.scale.active.run import processes, resident
from bench.scale.run import CASES, PATH, SENDERS, command, store
from comparison.boundary.run import PORTS, TIMEOUT, nginx_command
from tests.interop import server
from . import clocks

NGINX = "nginx x4"
ROUNDS = 5
SAMPLES = 4
CLIENT_TIMEOUT = 90


def plan(profile):
    for trial in range(1, (SAMPLES if profile else ROUNDS) + 1):
        for case in CASES_TO_TRACE:
            engines = [name for name in ENGINES if not profile or name != "Rattle"]
            random.Random(f"profile {profile} {trial} {case}").shuffle(engines)
            for engine in engines:
                yield trial, case, engine


def marker(client, expected):
    if not select.select([client.stdout], [], [], CLIENT_TIMEOUT)[0]:
        raise TimeoutError(expected)
    if client.stdout.readline() != expected + "\n":
        raise ValueError(f"missing {expected}")


def measure(proc, client, pids, sampler):
    marker(client, "ready")
    if sampler:
        sampler.start(pids)
    else:
        warm = resident(pids)
        state = clocks.begin(pids)
    client.stdin.write("go\n")
    client.stdin.flush()
    marker(client, "done")
    if sampler:
        sampler.stop()
    else:
        # Enumerate the tree only after stopping the inner process clocks.
        stats = clocks.end(state, current_tree(proc))
        stats.update(warm_kib=warm, end_kib=resident(pids))
    result, _ = client.communicate("ack\n", timeout=TIMEOUT)
    if client.returncode or proc.poll() is not None or sorted_tree(proc) != pids:
        raise RuntimeError("client failed or server process changed")
    n, wall, p50, p99, dials = result.strip().split(",")
    counts = dict(requests=int(n), dials=int(dials))
    if sampler:
        return counts
    return dict(**counts, wall_ns=int(wall), p50_us=float(p50), p99_us=float(p99), **stats)


def current_tree(proc):
    yield from sorted_tree(proc)


def sorted_tree(proc):
    return [proc.pid, *sorted(processes(proc.pid)[1:])]


def capture(engine, binary, load, case, work, sampler):
    size, connections, warmup, requests = CASES[case]
    port = PORTS["nginx" if engine == NGINX else engine]
    base = nginx_command(binary, work, port) if engine == NGINX else [binary, str(port)]
    cmd = command(engine, base, work, connections)
    if sampler:
        cmd = sampler.configure(cmd)
    args = (port, PATH, size, connections, SENDERS, warmup, requests)
    with server(["taskset", "-c", "0,1", *cmd], port) as proc:
        store(port, (bytes(range(256)) * (size // 256 + 1))[:size])
        pids = sorted_tree(proc)
        if len(pids) != (5 if engine == NGINX else 1):
            raise RuntimeError("unexpected server tree")
        with subprocess.Popen(["taskset", "-c", "2,3", load, *map(str, args)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                row = measure(proc, client, pids, sampler)
            finally:
                if sampler:
                    sampler.close()
                if client.poll() is None:
                    client.kill()
                    client.wait()
    if row["requests"] != requests:
        raise ValueError("incomplete scale run")
    if sampler:
        row.update(sampler.results(binary))
    return row


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("blood", "load", "nginx", "rattle", "libprofiler", "pprof"):
        parser.add_argument("--" + name, type=Path, required=name in ("blood", "load", "nginx"))
    args = parser.parse_args()
    profile = bool(args.libprofiler)
    if profile != bool(args.pprof) or profile == bool(args.rattle) or not __debug__:
        parser.error("use --rattle for timing or --libprofiler and --pprof for sampling, without -O")
    if any(k.startswith("CPUPROFILE") or k == "LD_PRELOAD" for k in os.environ):
        parser.error("run in an environment free of profiler overrides")
    os.sched_setaffinity(0, {4})
    binaries = {"Blood": args.blood, NGINX: args.nginx, "Rattle": args.rattle}
    print(json.dumps({k: digest(v) for k, v in vars(args).items() if v}), flush=True)
    for trial, case, engine in plan(profile):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            sampler = None
            if profile:
                from .sample import Sampler
                sampler = Sampler(args.libprofiler, args.pprof, work, engine == NGINX)
            row = capture(engine, binaries[engine].resolve(), args.load, case, work, sampler)
            print(json.dumps(dict(trial=trial, case=case, engine=engine, **row)), flush=True)


if __name__ == "__main__":
    main()
