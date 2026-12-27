"""Five short matched rounds, plus separate untimed system call counts."""
import argparse
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time

from bench.csharp.cpu.calls import count_calls
from bench.csharp.cpu.runnable.clocks import snapshot, attribute
from bench.library import memory, process_clock
from comparison.boundary.run import PORTS, nginx_command
from tests.interop import server
from ..run import CASES, PATH, SENDERS, command, store

SIZE, OPEN, WARM, COUNT = CASES["64 KiB"]
HOST = Path(__file__).resolve().parents[3] / "comparison/boundary/csharp/bin/Release/net11.0/Store.dll"
NAMES = ("on", "csharp", "off", "repeat-on", "repeat-csharp")


def plan(trace):
    if trace:
        yield from ((0, name) for name in ("on", "off", "csharp"))
        return
    # Each process appears in each position once.
    for i in range(5):
        for label in NAMES[i:] + NAMES[:i]:
            yield i + 1, label


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def identity(client, nginx):
    config = HOST.with_suffix(".runtimeconfig.json")
    if json.loads(config.read_text())["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("expected server GC configuration")
    files = (client, nginx, HOST, HOST.with_name("Http11.dll"), config)
    return {file.name: digest(file) for file in files}


def configuration(work, label, nginx):
    if label.endswith("csharp"):
        peer = PORTS["C#"]
        return command("C#", ["dotnet", str(HOST), str(peer)], work, OPEN), peer, None
    peer = PORTS["nginx"]
    cmd = command("nginx", nginx_command(nginx, work, peer), work, OPEN)
    config = work / "nginx.conf"
    text = config.read_text()
    if text.count("sendfile on;") != 1 or text.count("sendfile ") != 1:
        raise ValueError("unexpected sendfile directive")
    if label == "off":
        config.write_text(text.replace("sendfile on;", "sendfile off;"))
    return cmd, peer, digest(config)


def line(proc):
    if not select.select([proc.stdout], [], [], 90)[0]:
        raise TimeoutError("scale driver did not answer")
    return proc.stdout.readline().strip()


def run(client, port, pid, trace, *, workload=CASES["64 KiB"]):
    size, connections, warm, measured = workload
    count = 200 if trace else measured
    args = [client, str(port), PATH, *map(str, (size, connections, SENDERS, warm, count))]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            if line(child) != "ready":
                raise RuntimeError("warmup failed")
            pids = (pid, child.pid)
            clocks = [process_clock(p) for p in pids]
            before = [snapshot(p) for p in pids]
            watch = sum(row[0] == b"HTTP watch" for row in before[0].values())
            start = memory(pid, "smaps_rollup", "Pss")
            samples = []
            with count_calls([pid]) if trace else nullcontext() as calls:
                begin = [clock() for clock in clocks]
                child.stdin.write("go\n")
                child.stdin.flush()
                deadline = time.monotonic() + 90
                while not select.select([child.stdout], [], [], .025)[0]:
                    if time.monotonic() > deadline:
                        raise TimeoutError("incomplete measured period")
                    samples.append(memory(pid, "smaps_rollup", "Pss"))
                reply = line(child)
                totals = [clock() - t for clock, t in zip(clocks, begin, strict=True)]
            end = memory(pid, "smaps_rollup", "Pss")
            after = [snapshot(p) for p in pids]
            child.stdin.write("closed\n")
            child.stdin.flush()
            if child.wait(timeout=10) or child.stdout.read():
                raise RuntimeError("driver exit")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    n, wall, p50, p99, dials = reply.split(",")
    if int(n) != count:
        raise ValueError("reply count")
    base = dict(requests=int(n), watch=watch, dials=int(dials))
    if trace:
        return dict(**base, calls=calls)
    stats = [dict(cpu_ns=ns, **attribute(p, first, last, ns))
             for p, first, last, ns in zip(pids, before, after, totals, strict=True)]
    return dict(**base, wall_ns=int(wall), p50_us=float(p50), p99_us=float(p99),
                pss_kib=[start, *samples, end], server=stats[0], client=stats[1])


def capture(client, nginx, trace):
    pins = identity(client, nginx)
    for trial, label in plan(trace):
        with tempfile.TemporaryDirectory() as tmp:
            cmd, port, config = configuration(Path(tmp), label, nginx)
            print(trial, label, file=os.sys.stderr, flush=True)
            with server(cmd, port) as proc:
                store(port, bytes(range(256)) * (SIZE // 256))
                result = run(client, port, proc.pid, trace)
                if proc.poll() is not None:
                    raise ValueError("server stopped")
            if pins != identity(client, nginx):
                raise ValueError("binary changed")
            print(json.dumps(dict(trial=trial, label=label, hashes=pins, config=config,
                                  warmup=WARM, **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", type=Path)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    capture(args.client.resolve(), args.nginx.resolve(), args.trace)
