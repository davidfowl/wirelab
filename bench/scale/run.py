"""Compare large replies and many open connections, one Linux server process at a time.

Usage: python -m bench.scale.run --go-origin PATH --nginx PATH [--details new.jsonl] > new.csv
"""
import argparse
from contextlib import nullcontext
import csv
import json
import os
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile

from bench.library import memory, process_clock
from bench.scale.details import Details, machine
from comparison.boundary.run import PORTS, TIMEOUT, programs, receive
from tests.interop import server
from tests.library.consumers import request

# Reply bytes, open connections, warmup and measured GETs. Four requests are in flight in every case.
CASES = {
    "3 B": (3, 4, 20_000, 40_000),
    "64 KiB": (65_536, 4, 5_000, 20_000),
    "1 MiB": (1_048_576, 4, 500, 2_000),
    "100 open": (3, 100, 20_000, 40_000),
    "1000 open": (3, 1_000, 20_000, 40_000),
    "browser": (3, 4, 20_000, 40_000),
}
# The other cases send only Host. This one sends what a browser does, so reading the head counts.
HEADERS = {"browser": "".join(line + "\r\n" for line in (
    "User-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language: en-US,en;q=0.9",
    "Accept-Encoding: gzip, deflate, br, zstd",
    "Cache-Control: max-age=0",
    "Sec-Fetch-Dest: document",
    "Sec-Fetch-Mode: navigate",
    "Sec-Fetch-Site: same-origin",
    "Sec-Fetch-User: ?1",
    "Upgrade-Insecure-Requests: 1",
    "Referer: https://www.example.com/catalogue/page/2?sort=price&order=asc",
    "Cookie: session=0123456789abcdef0123456789abcdef; theme=dark; consent=yes",
))}
SENDERS = 4
PATH = "/stored-body"
# C# holds one slot per open connection. A few spare slots cover a connection that is still closing.
SPARE = 24
# Replay only. The original active and idle archives used one thread per connection.
OLD_BLOOD_MOST = 190 - SPARE
# The C listener uses eight workers by default. Request smaller pools explicitly.
C_POOLS = {"C17": None, "C17 x1": 1, "C17 x4": 4}
NGINX = {"nginx": 1, "nginx x4": 4, "nginx copy": 1}
# One nginx that copies files through user space. Measured only when asked for by name.
COPY = "nginx copy"
# The stores replying from a file (#417), C# compiled ahead of time. Also only by name.
FILES = {"C# file": "C# AOT", "Blood file": "Blood", "Rattle file": "Rattle"}
# The .NET stores once more, compiled ahead of time.
AOT = {"C# AOT": "comparison/boundary/csharp", "Kestrel AOT": "comparison/boundary/kestrel"}


def publish(engine, folder):
    out = folder / Path(AOT[engine]).name
    subprocess.run(["dotnet", "publish", AOT[engine], "-c", "Release", "-r", "linux-x64", "-p:PublishAot=true", "-o", out,
                    "--artifacts-path", folder / "artifacts", "--disable-build-servers"], check=True, stdout=sys.stderr)
    return str(out / ("Store" if engine == "C# AOT" else "Origin"))


def pool(connections):
    return dict(workers=8, connections=max(512, connections + SPARE))


def listener(name, connections):
    return dict(pool=pool(connections)) if name == "Blood" else {}


def historical_limit(row):
    """Only the archived thread-per-connection listener had this limit."""
    old = row["server"] == "Blood" and row["clients"] > OLD_BLOOD_MOST and "pool" not in row
    if old:
        if row["status"] != "worker limit" or set(row) != {"server", "clients", "round", "status"}:
            raise ValueError("expected historical worker limit")
    elif "pool" in row and (row["server"] != "Blood" or row["pool"] != pool(row["clients"])):
        raise ValueError("wrong worker pool")
    elif row["status"] == "worker limit":
        raise ValueError("unexpected worker limit")
    return old


def check_generation(rows):
    if len({"pool" in row for row in rows if row["server"] == "Blood"}) > 1:
        raise ValueError("mixed Blood listener generations")


def command(engine, cmd, work, connections):
    if engine in C_POOLS:
        base = [*cmd, str(pool(connections)["connections"])]
        return [*base, str(C_POOLS[engine])] if C_POOLS[engine] else base
    if engine in FILES:
        return [*command(FILES[engine], cmd, work, connections), str(work / "content")]
    if engine in ("Blood", "Rattle"):
        # Quiet connections need no worker (#270), so it keeps its default of 8.
        limits = pool(connections)
        return [*cmd, str(limits["workers"]), str(limits["connections"])]
    if engine in ("C#", "C# AOT"):
        return [*cmd, str(connections + SPARE)]
    if engine in NGINX:
        # Its defaults stop at 512 connections and copy files through user space.
        config = work / "nginx.conf"
        text = config.read_text()
        assert text.count("events {}") == text.count("access_log off;") == 1
        text = (text.replace("events {}", "events { worker_connections 4096; }")
                .replace("access_log off;", "access_log off;\n    sendfile " + ("off;" if engine == COPY else "on;")))
        if NGINX[engine] > 1:
            assert text.count("master_process off;") == 1
            text = text.replace("master_process off;", f"user root;\nworker_processes {NGINX[engine]};")
        config.write_text(text)
    return cmd


def store(port, payload):
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        head = f"Content-Length: {len(payload)}\r\nConnection: close\r\n".encode()
        peer.sendall(request(b"PUT", PATH.encode(), head) + payload)
        receive(reader, 201, b"")
        assert reader.read(1) == b""


def processes(pid):
    """The server and the nginx workers it started."""
    children = Path(f"/proc/{pid}/task/{pid}/children")
    try:
        return [pid, *map(int, children.read_text().split())]
    except FileNotFoundError:
        # Some Linux builds omit CONFIG_PROC_CHILDREN. Keep validating
        # the process count, including nginx workers, via their parent.
        Path(f"/proc/{pid}/status").stat()
        result = [pid]
        for status in Path("/proc").glob("[0-9]*/status"):
            try:
                lines = status.read_text(errors="replace").splitlines()
            except (ProcessLookupError, FileNotFoundError):
                continue
            if any(line.split() == ["PPid:", str(pid)] for line in lines):
                result.append(int(status.parent.name))
        return result


def content(size):
    return (bytes(range(256)) * (size // 256 + 1))[:size]


def port_of(engine):
    return PORTS["nginx" if engine in NGINX else FILES.get(engine, engine).removesuffix(" AOT")]


def measure(engine, cmd, load, size, connections, warmup, requests, headers="", observe=None):
    """Time one server. observe(server pids, client pid) surrounds the measured requests, outside the clock."""
    port = port_of(engine)
    with server(cmd, port) as proc:
        if engine not in FILES:
            store(port, content(size))
        pids = processes(proc.pid)
        assert len(pids) == (1 if NGINX.get(engine, 1) == 1 else 1 + NGINX[engine]), pids
        clocks = [process_clock(pid) for pid in pids]
        # Pss divides pages that nginx workers share, so the sum counts each page once.
        def held_kib():
            return sum(memory(pid, "smaps_rollup", "Pss") for pid in pids)

        idle = held_kib()
        with subprocess.Popen([load, *map(str, (port, PATH, size, connections, SENDERS, warmup, requests, headers))],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env=os.environ | {"SCALE_HISTOGRAM": "1" if observe else ""}) as client:
            assert client.stdout.readline() == "ready\n", engine
            with observe(pids, client.pid) if observe else nullcontext():
                begin = sum(clock() for clock in clocks)
                client.stdin.write("go\n")
                client.stdin.flush()
                line = client.stdout.readline()
                spent = sum(clock() for clock in clocks) - begin
                held = held_kib()
            histogram = client.stdout.readline() if observe else ""
            client.stdin.close()
            assert client.wait(TIMEOUT) == 0
        assert proc.poll() is None
    n, wall, p50, p99, dials = line.split(",")
    n, wall = int(n), int(wall)
    assert n == requests and spent > 0
    row = dict(requests=n, new_connections=int(dials), rps=round(n * 1e9 / wall),
               mib_per_s=round(n * size * 1e9 / wall / 2**20, 1), cpu_us_per_request=round(spent / n / 1000, 2),
               p50_us=p50, p99_us=p99, idle_kib=idle, end_kib=held)
    if observe:
        # Microseconds, rounded down to two digits, and how many replies took that long.
        row["latency_us"] = {at: int(count) for at, count in (pair.split(":") for pair in histogram.split())}
        assert sum(row["latency_us"].values()) == n
    return row


class Servers:
    """The load client, the .NET builds and the commands that start each server."""

    def __init__(self, args, build):
        self.args, self.load = args, str(build / "load")
        subprocess.run(["go", "build", "-o", self.load, "bench/scale/main.go"], check=True)
        asked = args.server or ()
        self.native = {name: publish(name, build) for name in AOT if args.aot and name in (args.server or AOT)}
        if "C# file" in asked and "C# AOT" not in self.native:
            self.native["C# AOT"] = publish("C# AOT", build)

    def names(self):
        asked = self.args.server or ()
        names = [*(name for name in NGINX if name != COPY or COPY in asked), "Go", "Node", "Kestrel", "C#", "Blood", "Rattle",
                 *self.native, *(name for name in FILES if name in asked)]
        if self.args.c17:
            names.extend(name for name in C_POOLS if name == "C17" or name in asked)
        return [name for name in names if name in (self.args.server or names)]

    def base(self, engine, work):
        if engine in C_POOLS:
            return [str(self.args.c17.resolve()), "--scale", str(PORTS[engine])]
        if FILES.get(engine, engine) in self.native:
            return [self.native[FILES.get(engine, engine)], str(port_of(engine))]
        return programs(work, self.args.go_origin, self.args.nginx)["nginx" if engine in NGINX else FILES.get(engine, engine)]

    def files(self):
        """The programs under test, for their digests."""
        words = set()
        for engine in self.names():
            with tempfile.TemporaryDirectory() as folder:
                words.update(self.base(engine, Path(folder))[:2])
        return sorted(word for word in words if Path(word).is_file())

    def measure(self, engine, case, trial, warmup=None, observe=None):
        size, connections, usual, requests = CASES[case]
        # A new folder gives nginx an empty store and an unchanged config each time.
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            if engine in FILES:
                (work / "content").write_bytes(content(size))
            cmd = command(engine, self.base(engine, work), work, connections)
            return dict(case=case, trial=trial, server=engine, body_bytes=size, connections=connections,
                        **measure(engine, cmd, self.load, size, connections, warmup or usual, requests, HEADERS.get(case, ""), observe))


def add_servers(parser):
    parser.add_argument("--go-origin", type=Path, required=True)
    parser.add_argument("--nginx", type=Path, required=True)
    parser.add_argument("--c17", type=Path, help="include the C17 listener built by src/c/build.sh")
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--server", action="append", help="measure only these")
    parser.add_argument("--warmup", type=int, help="GETs before the measured ones, instead of the case's own number")
    parser.add_argument("--aot", action="store_true", help="also measure the .NET servers with Native AOT")


def check_servers(parser, args):
    if args.c17:
        PORTS.update(dict.fromkeys(C_POOLS, 18128))
    elif C_POOLS.keys() & set(args.server or ()):
        parser.error("--server C17 needs --c17 PATH")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_servers(parser)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--details", type=Path, help="also write what each trial cost to this new file, one JSON record per line")
    args = parser.parse_args()
    check_servers(parser, args)
    writer = None
    with (tempfile.TemporaryDirectory() as build, args.details.open("x") if args.details else nullcontext() as details):
        ready = Servers(args, Path(build))
        if details:
            print(json.dumps(dict(machine=machine(ready.files()))), file=details, flush=True)
        for trial in range(1, args.trials + 1):
            for case in args.case or CASES:
                engines = ready.names()
                random.Random(f"{trial} {case}").shuffle(engines)
                for engine in engines:
                    observe = Details() if details else None
                    row = ready.measure(engine, case, trial, args.warmup, observe)
                    if details:
                        print(json.dumps(row | dict(details=observe.result)), file=details, flush=True)
                        del row["latency_us"]
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    sys.stdout.flush()


if __name__ == "__main__":
    main()
