"""Compare idle cost, the first request after a pause and the recovery of each store."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time
from unittest.mock import patch

from bench.library import process_clock
from bench.scale.active.run import (CONTROL, ENGINES, SAMPLE_SECONDS, WAVES, plan,
                                    processes, quantiles, resident, summarize)
from bench.scale.run import BLOOD_MOST, NGINX, PATH, command, store
from comparison.boundary.run import PORTS, TIMEOUT, programs, receive
from tests.interop import server
from .clocks import Clocks

SIZES = (100, 1000, 10000)
EMPTY_SECONDS = 10
PAUSE_SECONDS = 2
WARMERS = 16
RECOVERY = (1, 10, 60)
BODY = bytes(range(3))


@contextmanager
def launch(name, size, go, nginx, *, upload_limit=None):
    engine = "nginx x4" if name == CONTROL else name
    host = "nginx" if engine in NGINX else engine
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with patch.dict(PORTS, {host: port}):
            cmd = command(engine, programs(work, go, nginx)[host], work, size)
        if engine in NGINX and upload_limit is not None:
            config = work / "nginx.conf"
            text = config.read_text()
            assert text.count("http {") == 1
            config.write_text(text.replace("http {", f"http {{\n    client_max_body_size {upload_limit};"))
        if engine in NGINX and size == 10000:
            config = work / "nginx.conf"
            config.write_text(config.read_text().replace("worker_connections 4096;",
                                                        "worker_connections 12000;"))
        with server(cmd, port) as proc:
            store(port, BODY)
            pids = processes(proc.pid)
            if len(pids) != (5 if NGINX.get(engine) == 4 else 1):
                raise RuntimeError("unexpected process count")
            yield port, pids
            if proc.poll() is not None or sorted(processes(proc.pid)) != sorted(pids):
                raise RuntimeError("server or worker changed")


def fresh(port):
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
        receive(reader, 200, BODY)
        if reader.read(1):
            raise ValueError("expected EOF")


def burst(row, load, port, pids, *, windows=1):
    size = row["clients"]
    waves = WAVES if size == 100 else 1
    row["before_kib"] = resident(pids)
    clocks = [process_clock(pid) for pid in pids]
    cmd = [load, str(port), str(size), str(waves)]
    if size > 100:
        cmd.append(str(WARMERS))
        row["warmers"] = WARMERS
    with subprocess.Popen(cmd, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as client:
        try:
            begin = time.monotonic_ns()
            if not select.select([client.stdout], [], [], 30)[0] or client.stdout.readline() != "ready\n":
                row["status"] = "warmup failed"
                return
            row["setup_ns"] = time.monotonic_ns() - begin
            row["warm_kib"] = resident(pids)
            readings = []
            for _ in range(windows):
                clock = Clocks(pids).start()
                time.sleep(PAUSE_SECONDS)
                readings.append(clock.stop())
            row["quiet"] = readings[0]
            if windows > 1:
                row["later"] = readings[1:]
            row["paused_kib"] = resident(pids)
            samples = []
            before = sum(clock() for clock in clocks)
            client.stdin.write("go\n")
            client.stdin.flush()
            deadline = time.monotonic() + 45
            while not select.select([client.stdout], [], [], SAMPLE_SECONDS)[0]:
                if time.monotonic() > deadline:
                    row["status"] = "wave failed"
                    return
                samples.append(resident(pids))
            if client.stdout.readline() != "done\n":
                row["status"] = "wave failed"
                return
            cpu = sum(clock() for clock in clocks) - before
            row["end_kib"] = resident(pids)
            data = json.loads(client.stdout.readline())
            client.stdin.close()
            if client.wait(timeout=10):
                row["status"] = "client failed"
                return
            closed = time.monotonic_ns()
        finally:
            if client.poll() is None:
                client.kill()
                client.wait()
    if size > 100:
        gaps = data["gap_ns"]
        if len(gaps) != size or min(gaps) < row["quiet"]["elapsed_ns"]:
            raise ValueError("incomplete per-peer pause")
        row["gap_us"] = quantiles(gaps)
        row["shortest_gap_ns"] = min(gaps)
    first = dict(released_ns=data["released_ns"][:1], waves=data["waves"][:1])
    first["wall_ns"] = max(end for _, _, end in first["waves"][0])
    row.update(status="ok", cpu_ns=cpu, samples_kib=samples,
               first=summarize(first, size, 1), burst=summarize(data, size, waves))
    return closed


def recover(stack, row, port, pids, closed):
    with stack:
        if closed is not None:
            row["after"] = []
            for second in RECOVERY:
                elapsed = (time.monotonic_ns() - closed) / 1e9
                time.sleep(max(0, second - elapsed))
                stamp = time.monotonic_ns() - closed
                row["after"].append([stamp, resident(pids)])
        fresh(port)
        return row


def matrix(args, load):
    # Only the 100-client process serves a complete burst. Overlap the
    # subsequent quiet periods, never two waves or two connection setups.
    pending = []
    with ThreadPoolExecutor(max_workers=27) as tails, ExitStack() as cleanup:
        for n in range(1, args.rounds + 1):
            for size in args.size or SIZES:
                names = [name for rnd, _, name in plan(n, args.server or ENGINES, [size]) if rnd == n]
                batch = []
                for name in names:
                    row = dict(round=n, clients=size, server=name)
                    if name == "Blood" and size > BLOOD_MOST:
                        yield dict(row, status="worker limit")
                        continue
                    stack = cleanup.enter_context(ExitStack())
                    port, pids = stack.enter_context(launch(name, size, args.go_origin, args.nginx))
                    if size == 100:
                        batch.append((stack, row, port, pids))
                    else:
                        burst(row, load, port, pids)
                        fresh(port)
                        stack.close()
                        yield row
                if not batch:
                    continue
                clocks = [Clocks(pids).start() for _, _, _, pids in batch]
                time.sleep(EMPTY_SECONDS)
                for (_, row, _, _), clock in zip(batch, clocks):
                    row["empty"] = clock.stop()
                for stack, row, port, pids in batch:
                    closed = burst(row, load, port, pids)
                    pending.append(tails.submit(recover, stack.pop_all(), row, port, pids, closed))
                    while pending and pending[0].done():
                        yield pending.pop(0).result()
        for future in pending:
            yield future.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", required=True, type=Path)
    parser.add_argument("--nginx", required=True, type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--server", choices=ENGINES, action="append")
    parser.add_argument("--size", type=int, choices=SIZES, action="append")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("requires assertions and at least one round")
    with tempfile.TemporaryDirectory() as folder:
        load = Path(folder) / "active"
        source = Path(__file__).parents[1] / "active/main.go"
        subprocess.run(["go", "build", "-o", load, source], check=True)
        for row in matrix(args, load):
            print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
