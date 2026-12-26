"""Compare two library DLLs on identical, validated HTTP/1.1 connections."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from bench.library import drive, process_clock, PER_CONNECTION, PORTS
from tests.interop import server
from tests.library.consumers import request
from tests.server.admission.metrics import monitor

PORT = PORTS["C#"]
GET = request(b"GET", b"/control/links")
LAST = request(b"GET", b"/control/links", b"Connection: close\r\n")
WARMUP = 2048
N = 4096


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def throttle():
    stats = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    return int(stats["throttled_usec"]) * 1000


def client_wait():
    return int(Path("/proc/thread-self/schedstat").read_text().split()[1])


def launch(folder, hook, app, tier, client_cpu, server_cpu):
    env = monitor.environment(hook, folder)
    for key in list(env):
        if key.upper().startswith(("COMPLUS_", "DOTNET_")) and "TIERED" in key.upper():
            del env[key]
    if tier == "disabled":
        env["DOTNET_TieredCompilation"] = "0"
    cmd = ["taskset", "-c", str(server_cpu), "dotnet", str(app), str(PORT)]
    with server(cmd, PORT, env=env) as proc:
        if os.sched_getaffinity(proc.pid) != {server_cpu} or os.sched_getaffinity(0) != {client_cpu}:
            raise ValueError("unexpected affinity")
        clock = process_clock(proc.pid)
        warm = drive("C#", WARMUP // PER_CONNECTION, GET, LAST)
        if len(warm) != WARMUP:
            raise ValueError("incomplete warmup")
        with monitor.measure(proc.pid, folder) as counters:
            throttled = throttle()
            waiting = client_wait()
            client = time.process_time_ns()
            cpu = clock()
            start = time.monotonic_ns()
            samples = drive("C#", N // PER_CONNECTION, GET, LAST)
            finish = time.monotonic_ns()
            cpu = clock() - cpu
            client = time.process_time_ns() - client
            waiting = client_wait() - waiting
            throttled = throttle() - throttled
        if not counters["start_ns"] <= start < finish <= counters["end_ns"]:
            raise ValueError("meter did not bracket the workload")
        if proc.poll() is not None or len(samples) != N:
            raise ValueError("incomplete measured exchange")
    samples.sort()
    return dict(requests=N, warmup=WARMUP, cpu_ns=cpu, wall_ns=finish - start, client_cpu_ns=client,
                client_wait_ns=waiting, throttled_ns=throttled,
                p50_ns=samples[math.ceil(.50*N)-1], p99_ns=samples[math.ceil(.99*N)-1],
                allocated_bytes=counters["allocated_bytes"], peak_rss_bytes=counters["peak_rss_bytes"],
                worker_wait_ns=counters["worker_wait_ns"], meter=counters)


def run(root, output, client_cpu, server_cpu):
    original = os.sched_getaffinity(0)
    if client_cpu == server_cpu or not {client_cpu, server_cpu} <= original:
        raise ValueError("choose two distinct CPUs in the current mask")
    from build import LIBRARIES, REVISION
    manifest = json.loads((root / "builds.json").read_text())
    if manifest["store"] != REVISION or manifest["libraries"] != LIBRARIES:
        raise ValueError("unexpected build revisions")
    for side in LIBRARIES:
        if {p.name: digest(p) for p in (root / side).iterdir()} != manifest["sha256"][side]:
            raise ValueError("deployed files changed")
    apps = {side: root / side / "Store.dll" for side in ("before", "after")}
    if len({digest(path) for path in apps.values()}) != 1:
        raise ValueError("store assemblies differ")
    versions = {side: digest(path.with_name("Http11.dll")) for side, path in apps.items()}
    if len(set(versions.values())) != 2:
        raise ValueError("expected different libraries")
    with tempfile.TemporaryDirectory() as tmp, output.open("x") as log:
        folder = Path(tmp)
        hook = monitor.build(folder)
        common = dict(client_cpu=client_cpu, server_cpu=server_cpu, meter_sha=digest(hook),
                      store_sha=digest(apps["before"]), request_sha=hashlib.sha256(GET*63 + LAST).hexdigest())
        try:
            os.sched_setaffinity(0, {client_cpu})
            for tier in ("default", "disabled"):
                for pair in range(1, 9):
                    for side in (apps if pair % 2 else reversed(apps)):
                        identity = dict(**common, tier=tier, pair=pair, build=side, library_sha=versions[side])
                        print(tier, pair, side, flush=True)
                        try:
                            result = launch(folder, hook, apps[side], tier, client_cpu, server_cpu)
                        except Exception as error:
                            print(json.dumps(dict(**identity, error=repr(error))), file=log, flush=True)
                            raise
                        print(json.dumps(dict(**identity, **result)), file=log, flush=True)
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2, required=True, metavar=("CLIENT", "SERVER"))
    args = parser.parse_args()
    if not __debug__ or PER_CONNECTION != 64:
        parser.error("enable assertions and use 64 requests per connection")
    run(args.builds.resolve(), args.output, *args.cpus)
