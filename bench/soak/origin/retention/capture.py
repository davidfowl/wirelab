"""Local RC12 retention probe. Run each origin separately in a private Linux namespace."""
import argparse
import asyncio
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import resource
import socket
from time import monotonic_ns, sleep

from bench.library import memory
from bench.soak import paced, run
from bench.soak.origin import CONNECTIONS, WORKERS, admission, proxied, recovery, sockets
from bench.soak.origin.observer import rollup

driver = import_module("evidence.server_build.97696b55.resources.check")
ROOT = Path(__file__).resolve().parents[4]
RECORDS = ROOT / "evidence/server_build/d51511ae"
LANGUAGES = {"C#": "dotnet", "Blood": "blood", "Rattle": "rattle"}
COUNTS = (40, 120)


def inputs(server, app, nginx):
    kit = json.loads((RECORDS / "load" / (LANGUAGES[server] + ".json")).read_bytes())
    for path, digest in kit["files"].items():
        if sha256((app / Path(path).name).read_bytes()).hexdigest() != digest:
            raise ValueError("load host differs from RC12")
    proxy = sha256(nginx.read_bytes()).hexdigest()
    if f"{proxy}  peers/nginx/objs/nginx" not in (RECORDS / "interop/SHA256SUMS").read_text().splitlines():
        raise ValueError("different nginx")
    return dict(build=kit["revision"], files=kit["files"], nginx=proxy)


def sample(pid, origin):
    process = Path("/proc") / str(pid)
    point = sockets.snapshot(pid, origin)
    point.update(fds=len(list((process / "fd").iterdir())), threads=run.holding(pid)["threads"],
                 rss_kib=memory(pid, "status", "VmRSS"), hwm_kib=memory(pid, "status", "VmHWM"),
                 rollup=rollup.read(process))
    sockets.recheck(pid, point["listener"])
    return point


def capture(args, record):
    name = args.server
    if {s for _, s in socket.if_nameindex()} != {"lo"}:
        raise ValueError("requires isolated loopback")
    if name == "C#":
        run.SERVERS[name] = ["dotnet", str(args.app / "Probe.dll")]
        os.environ["DOTNET_GCHeapHardLimit"] = hex(run.HEAP_LIMIT)
    else:
        run.SERVERS[name] = [str(args.app / "soak")]
    resource.setrlimit(resource.RLIMIT_NOFILE, (512, 512))
    record.update(server=name, cadence=args.cadence, planned=args.waves, inputs=inputs(name, args.app, args.nginx),
                  waves=[], outcomes={}, drained=False)
    with admission.origin_server(name, WORKERS, run.BUDGET, connections=CONNECTIONS,
                                 totals=record["outcomes"]) as (origin, pid):
        with proxied.recorded_edge(args.nginx, origin, record) as (port, _, _):
            asyncio.run(recovery.baseline(pid, origin))
            record["startup"] = sample(pid, origin)
            start = monotonic_ns()
            for i in range(args.waves):
                row = dict(samples=[], queries=0, finished=0, refusal=[], start_ns=monotonic_ns())
                record["waves"].append(row)
                task = driver.wave(pid, origin, port, row, offset=2 * i)
                asyncio.run(asyncio.wait_for(task, paced.EXCHANGE_TIMEOUT))
                row["idle_ns"] = monotonic_ns()
                due = start + (i + 1) * args.cadence * 10**9
                sleep(max(2, (due - row["idle_ns"]) / 10**9))
                row["quiet"] = sample(pid, origin)
                print(name, i + 1, row["quiet"]["rollup"]["rss_kib"], flush=True)
    record["drained"] = True
    if inputs(name, args.app, args.nginx) != record["inputs"]:
        raise ValueError("input files changed")
    record["checked_after"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=LANGUAGES)
    parser.add_argument("app", type=Path)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cadence", type=int, choices=(3, 30), default=30)
    parser.add_argument("--waves", type=int, choices=COUNTS, default=40)
    args = parser.parse_args()
    record = {}
    with args.output.open("x") as output:
        try:
            capture(args, record)
        finally:
            json.dump(record, output)
