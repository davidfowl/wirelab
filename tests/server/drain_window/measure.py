"""Compare the .NET 11 task board before and after deferring the discard window."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from itertools import permutations, repeat
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from bench.deployment.footprint.after_drain.eof.instrument import edit
from bench.deployment.footprint.board.drain import late
from bench.deployment.footprint.run import PORT, child, ready, sample
from bench.library import memory, process_clock
from comparison.boundary.run import receive
from tests.interop import port_lock

PIN = "ddeb4340b1b72b4808c3b7f20610118f32090382"
PEERS = 1000


def build(tree, variant):
    app = tree / "examples/apps/csharp"
    archive = subprocess.check_output(["git", "archive", PIN, "Directory.Build.props", "global.json",
                                       "src/csharp", "examples/apps/csharp"])
    subprocess.run(["tar", "-x"], cwd=tree, input=archive, check=True)
    if variant == "first":
        patch = Path(__file__).with_name("deferred.patch").read_bytes()
        subprocess.run(["git", "apply", "-"], cwd=tree, input=patch, check=True)
    elif variant == "deferred":
        shutil.copyfile("src/csharp/Server.cs", tree / "src/csharp/Server.cs")
    # Both builds use the same longer deadline so all clients can pause at once.
    edit(app / "Program.cs", "    MaxBodyBytes =", """    MaxConnections = 1024,
    DrainTimeout = TimeSpan.FromSeconds(30),
    MaxBodyBytes =""")
    subprocess.run(["dotnet", "build", app, "-c", "Release", "--disable-build-servers",
                    f"-p:PathMap={tree}=/src", "-v:q"], stdout=sys.stderr, check=True)
    return app / "bin/Release/net11.0"


def paused(sockets):
    for _ in range(PEERS):
        peer = sockets.enter_context(socket.create_connection(("127.0.0.1", PORT), timeout=5))
        peer.sendall(b"GET /tasks/1 HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        with peer.makefile("rb") as reader:
            receive(reader, 200, late.PAYLOAD)
            if reader.read(1):
                raise ValueError("expected server FIN")
        yield peer


def run(variant, path, batch):
    with port_lock(PORT), child(["taskset", "-c", "0,1", "dotnet", path / "Apps.dll", str(PORT)]) as proc:
        ready(proc)
        pid = proc.pid
        late.board.seed(PORT, late.PAYLOAD)
        cpu = process_clock(pid)
        groups = []
        with ThreadPoolExecutor(late.WORKERS) as pool:
            for size in (0, *late.sizes(batch)):
                late.drained({pid})
                start = cpu()
                outcomes = Counter(pool.map(late.exchange, repeat(b"x" * size, late.COUNT)))
                late.drained({pid})
                groups.append(dict(size=size, cpu_ns=cpu() - start, outcomes=outcomes))
        with ExitStack() as sockets:
            group = list(paused(sockets))
            samples = []
            for data in (b"", b"x"):
                if data:
                    for peer in group:
                        peer.sendall(data)
                time.sleep(.2)
                if sample(pid, PORT) != dict(listening=1, other=PEERS, duplicates=0, established=0):
                    raise ValueError("lost half-closed peers")
                samples.append(memory(pid, "smaps_rollup", "Pss"))
            start = cpu()
        late.drained({pid})
        return dict(batch=batch, variant=variant, peers=PEERS, pss_kib=samples,
                    release_cpu_ns=cpu() - start, groups=groups,
                    library=sha256((path / "Http11.dll").read_bytes()).hexdigest())


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable output assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", action="store_true", help="repeat the first single-read experiment")
    args = parser.parse_args()
    with TemporaryDirectory() as first, TemporaryDirectory() as second:
        stock, candidate = build(Path(first), "stock"), build(Path(second), "first" if args.first else "deferred")
        if (stock / "Apps.dll").read_bytes() != (candidate / "Apps.dll").read_bytes():
            raise ValueError("host changed")
        os.sched_setaffinity(0, {4})
        for batch, order in enumerate(permutations(["stock", "deferred", "repeat"]), 1):
            for variant in order:
                print(json.dumps(run(variant, candidate if variant == "deferred" else stock, batch)), flush=True)
