"""Compare fixed worker budgets, keeping each host alive across all five stages."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

from ..mixed.run import (LANES, TIMEOUT, batch, command, expect, read, request, send,
                         setting, verify)

STAGES = ((0, 2000), (1, 500), (2, 500), (2, 500), (0, 6000))
MODES = (("eager", 2), ("demand", 2), ("eager", 32), ("demand", 32))


def order():
    for i in range(4):
        for offset in (0, 1, 3, 2):
            yield i + 1, *MODES[(i + offset) % 4]


def snapshot(server):
    started, rss, threads = expect(server, "sample", 3)
    smaps = Path(f"/proc/{server.pid}/smaps_rollup").read_text().splitlines()
    pss, = [int(line.split()[1]) * 1024 for line in smaps if line.startswith("Pss:")]
    return dict(started=started, rss=rss, threads=threads, pss=pss)


def trial(binary, number, mode, limit):
    args = ["taskset", "-c", "2,3", "dotnet", binary, mode, str(limit)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as server:
        try:
            port, setup = map(int, read(server))
            stages = []
            with ExitStack() as stack:
                peers = []
                for _ in range(LANES + 2):
                    peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), TIMEOUT))
                    peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    send(peer, request(b"ping", False), False)
                    verify(peer, b"ok", False)
                    peers.append(peer)
                with ThreadPoolExecutor(max_workers=LANES) as pool:
                    command(server, "begin")
                    warm = snapshot(server)
                    for i, (holds, ms) in enumerate(STAGES, 1):
                        command(server, "run")
                        expect(server, "run")
                        traffic = batch(server, peers, pool, i, ms)
                        cpu, allocated = expect(server, "cost", 2)
                        stages.append(dict(holds=holds, cpu_ns=cpu, allocated=allocated,
                                           sample=snapshot(server), traffic=traffic))
            command(server, "stop")
            expect(server, "done")
            if server.wait(timeout=TIMEOUT) or server.stdout.read():
                raise ValueError("unclean shutdown")
            return dict(round=number, mode=mode, limit=limit, setup_ns=setup, warm=warm, stages=stages)
        finally:
            if server.poll() is None:
                server.kill()


if __name__ == "__main__":
    if os.sched_getaffinity(0) != {0, 1}:
        raise ValueError("pin driver to CPUs 0,1 and allow server CPUs 2,3")
    with setting("default"):
        for key in order():
            print(*key, file=sys.stderr, flush=True)
            print(json.dumps(trial(Path(sys.argv[1]), *key), separators=(",", ":")), flush=True)
