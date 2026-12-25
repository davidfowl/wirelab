"""Compare two Linux hello servers at idle and during serial HTTP/1.1 reuse."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from math import ceil
from pathlib import Path
import select
import socket
import sys
import time

from bench.library import PER_CONNECTION, memory, process_clock
from tests.interop import server
from tests.library.consumers import HELLO, response
from tests.library.outcomes import free_port

PEERS = 6
IDLE_SECONDS = 2
WARMUP = 2
GET = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"
LAST = b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"


def switches(pid):
    # Linux reports voluntary and involuntary context switches per thread.
    return sum(int(line.split()[1]) for task in Path(f"/proc/{pid}/task").glob("*/status")
               for line in task.read_text().splitlines() if "_ctxt_switches:" in line)


def quiet(peers):
    if select.select([peer for peer, _ in peers], [], [], 0)[0]:
        raise AssertionError("unexpected data or EOF during the idle interval")


def idle(address, pid, cpu):
    with ExitStack() as stack:
        peers = []
        for _ in range(PEERS):
            peer = stack.enter_context(socket.create_connection(address, 5))
            reader = stack.enter_context(peer.makefile("rb"))
            peer.sendall(GET)
            response(reader, 200, HELLO)
            peers.append((peer, reader))

        # The initial receive can wake during the old 100 ms settling
        # interval. Include that interval separately from the quiet sample.
        first_switches = switches(pid)
        first_cpu = cpu()
        first_time = time.monotonic_ns()
        time.sleep(.1)
        quiet(peers)
        initial = switches(pid)
        charged = cpu()
        start = time.monotonic_ns()
        time.sleep(IDLE_SECONDS)
        wall = time.monotonic_ns() - start
        used = cpu() - charged
        changes = switches(pid) - initial
        rss = memory(pid, "smaps_rollup", "Rss")
        quiet(peers)

        # Prove each of the same connections can still serve a request.
        for peer, reader in peers:
            peer.sendall(LAST)
            response(reader, 200, HELLO)
            assert reader.read(1) == b""
    return dict(idle_peers=PEERS, idle_wall_ms=round(wall / 1e6, 3),
                idle_cpu_us=round(used / 1e3, 3), context_switches=changes, rss_kib=rss,
                settle_ms=round((start - first_time) / 1e6, 3),
                settle_cpu_us=round((charged - first_cpu) / 1e3, 3),
                settle_switches=initial - first_switches)


def serial(address, cpu, batches):
    samples = []
    for batch in range(WARMUP + batches):
        if batch == WARMUP:
            start = time.monotonic_ns()
            charged = cpu()
        with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
            for index in range(PER_CONNECTION):
                sent = time.monotonic_ns()
                peer.sendall(LAST if index == PER_CONNECTION - 1 else GET)
                response(reader, 200, HELLO)
                if batch >= WARMUP:
                    samples.append(time.monotonic_ns() - sent)
            assert reader.read(1) == b""
    used = cpu() - charged
    wall = time.monotonic_ns() - start
    p99 = sorted(samples)[ceil(.99 * len(samples)) - 1]
    return dict(requests=len(samples), cpu_us_per_request=round(used / len(samples) / 1e3, 3),
                p99_client_us=round(p99 / 1e3, 3), serial_wall_ms=round(wall / 1e6, 3))


def trial(binary, batches, row, server_cpu=None):
    row["sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
    port = free_port()
    command = [str(binary.resolve()), str(port)]
    if server_cpu is not None:
        command = ["taskset", "-c", str(server_cpu), *command]
    with server(command, port) as process:
        row["client_cpus"] = sorted(os.sched_getaffinity(0))
        row["server_cpus"] = sorted(os.sched_getaffinity(process.pid))
        if server_cpu is not None and row["server_cpus"] != [server_cpu]:
            raise RuntimeError("unexpected server affinity")
        address = ("127.0.0.1", port)
        cpu = process_clock(process.pid)
        row.update(idle(address, process.pid, cpu))
        row.update(serial(address, cpu, batches))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True, help="baseline hello executable")
    parser.add_argument("--after", type=Path, default=Path("src/rattle/bazel-bin/hello"))
    parser.add_argument("--server-cpu", type=int, help="pin the listener separately with Linux taskset")
    parser.add_argument("--pairs", type=int, default=2)
    parser.add_argument("--batches", type=int, default=24, help="measured connections per process")
    args = parser.parse_args()
    if sys.platform != "linux" or not __debug__ or min(args.pairs, args.batches) < 1:
        parser.error("use Linux with assertions enabled and positive counts")

    failed = False
    for pair in range(1, args.pairs + 1):
        for name in (("before", "after") if pair % 2 else ("after", "before")):
            row = dict(pair=pair, build=name)
            try:
                trial(getattr(args, name), args.batches, row, args.server_cpu)
            except (OSError, AssertionError, RuntimeError) as error:
                row["error"] = repr(error)
                failed = True
            print(json.dumps(row), flush=True)
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
