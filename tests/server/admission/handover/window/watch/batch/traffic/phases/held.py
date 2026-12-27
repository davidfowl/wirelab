"""Keep the same 448 clients active and vary only silent occupancy."""
from contextlib import ExitStack
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import socket
import sys
from time import monotonic_ns, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library.idle_slots import Client, SETTLE
from ..run import CAPACITY, ORDER, keep, require

ACTIVE = CAPACITY - CAPACITY // 8
LEVELS = (ACTIVE, CAPACITY - 1, CAPACITY)
ROUNDS = 2


def schedule(reverse):
    triples = list(permutations(LEVELS))
    yield from reversed(triples) if reverse else triples


def measure(binary, policy, block):
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    with server([str(binary), str(port)], port) as proc, ExitStack() as stack:
        os.sched_setaffinity(0, {0})
        sleep(SETTLE)
        clock = process_clock(proc.pid)

        def warm():
            c = Client(port)
            stack.callback(c.close)
            keep(c.get())
            return c

        clients = [warm() for _ in range(ACTIVE)]
        silent, samples = [], []
        for triple in schedule(block):
            for held in triple:
                while len(silent) + ACTIVE > held:
                    silent.pop().close()
                while len(silent) + ACTIVE < held:
                    silent.append(warm())
                # Give the server time to observe client departures.
                sleep(SETTLE)
                require(not any(c.closed() for c in clients + silent), "missing warm socket")
                start, host, cpu = monotonic_ns(), process_time_ns(), clock()
                replies = 0
                for _ in range(ROUNDS):
                    for client in clients:
                        keep(client.get())
                        replies += 1
                sample = dict(server_ns=clock()-cpu, client_ns=process_time_ns()-host,
                              elapsed_ns=monotonic_ns()-start, replies=replies, held=held,
                              pss_kib=memory(proc.pid, "smaps_rollup", "Pss"))
                require(not any(c.closed() for c in clients + silent), "ended without pressure")
                samples.append(sample)
        require(proc.poll() is None, "server exited")
        return dict(block=block, policy=policy, samples=samples, peak_kib=memory(proc.pid, "status", "VmHWM"),
                    sha256=sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin CPUs 0,1")
    for i, name in enumerate(ORDER):
        binary = Path(sys.argv[1]).resolve() / name / "examples/blood/probe"
        print(json.dumps(measure(binary, name, i // 2), separators=(",", ":")), flush=True)
