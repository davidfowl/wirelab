"""What is left after a full collection? Needs the store with collect.patch in BUILD/aot-probe
and, for --server-gc, in BUILD/aot-probe-server.

Usage: python -m bench.deployment.smallest.collect BUILD [--rounds 5] [--server-gc] > new.csv
"""
import argparse
import csv
from pathlib import Path
import subprocess
import sys
import urllib.request

from bench.library import memory
from bench.scale.run import store
from comparison.boundary.run import PORTS, TIMEOUT
from tests.interop import server
from .run import sockets

CONNECTIONS = 1_000
# Warmup and measured GETs of three clients in turn, each with its own connections.
LOADS = ((1_000, 100), (20_000, 40_000), (150_000, 40_000))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--server-gc", action="store_true")
    args = parser.parse_args()
    port = PORTS["C#"]
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("round step sockets pss_kib heap_kib committed_kib gen0 gen1 gen2".split())
    for turn in range(1, args.rounds + 1):
        setup = (["DOTNET_gcServer=1", str(args.build / "aot-probe-server/Store")] if args.server_gc else
                 ["DOTNET_gcServer=0", "DOTNET_GCgen0size=0x100000", str(args.build / "aot-probe/Store")])
        cmd = ["env", *setup, str(port), str(CONNECTIONS + 24)]
        with server(cmd, port) as proc:
            def show(step, target="heap"):
                held = sockets([proc.pid]), memory(proc.pid, "smaps_rollup", "Pss")
                text = direct.open(f"http://127.0.0.1:{port}/{target}", timeout=TIMEOUT).read().decode()
                values = dict(item.split("=", 1) for item in text.split() if "=" in item)
                writer.writerow([turn, step, *held, values["now"], values["committed"], *values["counts"].split("/")])
                sys.stdout.flush()
                return held[0]

            def collect():
                direct.open(f"http://127.0.0.1:{port}/collect", timeout=TIMEOUT).read()

            store(port, bytes(range(3)))
            show("start")
            for warmup, requests in LOADS:
                load = [args.build / "load", port, "/stored-body", 3, CONNECTIONS, 4, warmup, requests]
                with subprocess.Popen([*map(str, load)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
                    assert client.stdout.readline() == "ready\n"
                    client.stdin.write("go\n")
                    client.stdin.flush()
                    assert client.stdout.readline()
                    assert show(f"{warmup + requests} GETs") >= CONNECTIONS
                    if (warmup, requests) == LOADS[-1]:
                        collect()
                        assert show("collected") >= CONNECTIONS
                    client.stdin.write("x")
                    client.stdin.close()
                    assert client.wait(TIMEOUT) == 0
            collect()
            show("closed and collected")


if __name__ == "__main__":
    main()
