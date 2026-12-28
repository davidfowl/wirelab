"""Run the handoff's fresh-connection comparison with disjoint CPU affinities."""
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import sys
import time

from bench.csharp.cpu.runnable import clocks
from .... import run
from ....first_fill.paced import run as affinity
from ....report import require
from ...capture import wait

ARMS = ("stock", "scoped", "repeat")
ENGINES = ("jit", "aot")
WARM, MEASURED = 10_000, 20_000
PEERS, SLOTS = 4, 1024
JIT = ("Store.dll", "Http11.dll", "Store.runtimeconfig.json")


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for engine in ENGINES if batch % 2 else reversed(ENGINES):
            for arm in order:
                yield batch, engine, arm


def pins(root):
    paths = ["close/load"]
    for arm in ARMS[:2]:
        paths += [f"{arm}/Store", *(f"{arm}/jit/{name}" for name in JIT)]
    return {key: sha256((root / key).read_bytes()).hexdigest() for key in paths}


def window(server, client, driver):
    affinity.check_affinity([server.pid], client.pid, driver)
    actors = (server.pid, client.pid)
    cpu = [run.process_clock(pid) for pid in actors]
    before = [clocks.snapshot(pid) for pid in actors]
    throttle = affinity.throttling()
    start = [clock() for clock in cpu]
    begin = time.monotonic_ns()
    client.stdin.write("go\n")
    client.stdin.flush()
    count, wall, p50, p99, redials = run.line(client).split(",")
    elapsed = time.monotonic_ns() - begin
    durations = [clock() - t for clock, t in zip(cpu, start)]
    delta = affinity.throttling()
    delta.subtract(throttle)
    after = [clocks.snapshot(pid) for pid in actors]
    affinity.check_affinity([server.pid], client.pid, driver)
    require(int(count) == int(redials) == MEASURED, "missing fresh GET or redial")
    stats = [dict(cpu_ns=ns, **clocks.attribute(pid, a, b, ns))
             for pid, a, b, ns in zip(actors, before, after, durations, strict=True)]
    return dict(checked=int(count), redials=int(redials), wall_ns=int(wall), elapsed_ns=elapsed,
                p50_us=float(p50), p99_us=float(p99), server=stats[0], client=stats[1], cgroup=dict(delta))


def trial(root, batch, engine, arm):
    folder = "stock" if arm == "repeat" else arm
    binary = f"{folder}/jit/Store.dll" if engine == "jit" else f"{folder}/Store"
    command = ["dotnet", root / binary] if engine == "jit" else [root / binary]
    driver = root / "close/load"
    load = ["taskset", "-c", "4", "env", "GOMAXPROCS=1", driver, str(run.PORT), "/stored-body",
            "3", str(PEERS), str(PEERS), str(WARM), str(MEASURED)]
    with run.port_lock(run.PORT), run.child([*command, str(run.PORT), str(SLOTS)]) as server:
        run.ready(server)
        run.store(run.PORT, bytes(range(3)))
        with run.child(load) as client:
            require(run.line(client) == "ready", "warmup")
            measured = window(server, client, driver)
            # The final four redials can still be in the listener backlog.
            until = time.monotonic() + 1
            sockets = run.sample(server.pid, run.PORT)
            expected = dict(listening=1, established=PEERS, other=0, duplicates=0)
            while sockets != expected and time.monotonic() < until:
                time.sleep(.01)
                sockets = run.sample(server.pid, run.PORT)
            run.check(sockets, PEERS)
            pss = run.memory(server.pid, "smaps_rollup", "Pss")
            client.stdin.write("x")
            client.stdin.close()
            require(client.wait(timeout=10) == 0, "client exit")
        wait(server, 1)
        start = time.monotonic_ns()
        time.sleep(.25)
        drained_pss = run.memory(server.pid, "smaps_rollup", "Pss")
        empty = run.sample(server.pid, run.PORT)
        run.check(empty, 0)
        quiet = time.monotonic_ns() - start
    return dict(batch=batch, engine=engine, arm=arm, binary=binary, slots=SLOTS, peers=PEERS,
                warmup=WARM, sockets=sockets, pss=pss, drained_pss=drained_pss, empty=empty,
                quiet_ns=quiet, server_cpus=sorted(affinity.SERVER), client_cpus=sorted(affinity.DRIVER),
                **measured)


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == affinity.SERVER and os.getenv("DOTNET_PROCESSOR_COUNT") == "4",
            "use assertions, four processors and server CPUs 0-3")
    require(not any(k.upper().startswith(("COMPLUS_GC", "DOTNET_GC")) for k in os.environ),
            "unset GC overrides")
    builds = pins(root)
    limit = Path("/sys/fs/cgroup/cpu.max")
    header = dict(builds=builds, cpu_max=limit.read_text().strip())
    with (root / "trials.jsonl").open("x") as out:
        print(json.dumps(header), file=out, flush=True)
        for case in schedule():
            print(*case, flush=True)
            print(json.dumps(trial(root, *case), separators=(",", ":")), file=out, flush=True)
    require(builds == pins(root) and limit.read_text().strip() == header["cpu_max"], "inputs changed")


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve())
