"""Compare .NET 11 HTTP/1.1 clients on identical persistent proxy traffic."""
import argparse
import itertools
import os
import socket
import subprocess

from conformance.source import receive

GET = b"GET http://origin.test/items?id=7 HTTP/1.1\r\nHost: origin.test\r\n\r\n"
FINAL = b"HTTP/1.1 204 No Content\r\n\r\n"


def measure(engine, warmup, count, baseline):
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(15)
        dll = baseline if engine == "before" else "bench/csharp/bin/Release/net11.0/AllocationProbe.dll"
        args = ["dotnet", dll, "--forward", "http11" if engine == "before" else engine,
                str(server.getsockname()[1]), str(warmup), str(count)]
        env = dict(os.environ, DOTNET_TieredCompilation="0")
        with subprocess.Popen(args, stdout=subprocess.PIPE, env=env) as child:
            try:
                with server.accept()[0] as peer:
                    peer.settimeout(10)
                    peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    for _ in range(warmup + count):
                        receive(peer, GET)
                        peer.sendall(FINAL)
                    if peer.recv(1):
                        raise ValueError("unexpected bytes after last GET")
                output, _ = child.communicate(timeout=10)
                if child.returncode:
                    raise RuntimeError(f"{engine} exited {child.returncode}")
                alloc, cpu, wall, peak = map(int, output.split(b","))
                return f"{alloc},{cpu},{wall},{peak}"
            finally:
                if child.poll() is None:
                    child.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--warmup", type=int, default=4096)
    parser.add_argument("--count", type=int, default=16384)
    parser.add_argument("--baseline", help="additional archived Release AllocationProbe.dll to compare")
    args = parser.parse_args()
    if min(args.pairs, args.warmup, args.count) < 1:
        parser.error("expected positive counts")
    print("pair,engine,warmup,count,allocated_bytes,cpu_100ns,wall_100ns,peak_rss_bytes")
    for pair in range(1, args.pairs + 1):
        order = ("http11", "sockets")
        if args.baseline:
            # Balance all six permutations of the three engines.
            order = list(itertools.permutations((*order, "before")))[(pair - 1) % 6]
        elif not pair % 2:
            order = reversed(order)
        for engine in order:
            print(pair, engine, args.warmup, args.count, measure(engine, args.warmup, args.count, args.baseline),
                  sep=",", flush=True)
