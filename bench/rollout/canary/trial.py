"""Rehearse a sampled GET on loopback. Never configure a running proxy."""
import argparse
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"
BODY = b"Hello World!"
PATH = "/wirelab/hello"


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def wait_ready(proc, port):
    until = time.monotonic() + 10
    while proc.poll() is None and time.monotonic() < until:
        try:
            with socket.create_connection((HOST, port), timeout=.2):
                return
        except OSError:
            time.sleep(.02)
    raise RuntimeError("listener did not start")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise


@contextmanager
def edge(nginx, origin, *, all_requests=False, template=None):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "logs").mkdir()
        flag = root / "enabled"
        port = free_port()
        text = (HERE / "nginx.conf.in").read_text() if template is None else template
        if all_requests:
            text = text.replace("1%  1;\n        *   0;", "*   1;")
        config = root / "nginx.conf"
        config.write_text(text.replace("EDGE_PORT", str(port)).replace("ORIGIN_PORT", str(origin))
                          .replace("FLAG_PATH", str(flag)))
        cmd = [nginx.resolve(), "-e", "stderr", "-p", directory + "/", "-c", config]
        if os.geteuid() == 0:
            # Otherwise the worker runs as nobody, cannot look inside this
            # private directory and never sees the flag.
            cmd += ["-g", "user root;"]
        subprocess.run([*cmd, "-t", "-q"], check=True)
        proc = subprocess.Popen(cmd)
        try:
            wait_ready(proc, port)
            yield port, flag, root / "attempts.log"
        finally:
            stop(proc)


def request(port, path):
    start = time.perf_counter_ns()
    client = HTTPConnection(HOST, port, timeout=2)
    try:
        client.request("GET", path, headers={"Connection": "close"})
        response = client.getresponse()
        body = response.read()
        if (response.version, response.status, body) != (11, 200, BODY):
            raise ValueError("unexpected client reply")
        return time.perf_counter_ns() - start
    finally:
        client.close()


def summarize(phase, rows, elapsed):
    groups = {}
    selected = 0
    expected = {"enabled": "candidate", "down": "fallback"}.get(phase, "local")
    for line, ns in zip(rows, elapsed, strict=True):
        route, sample, upstream, status, size, _, _ = line.split()
        if sample not in ("0", "1") or status != "200" or int(size) != len(BODY):
            raise ValueError("edge status or size")
        selected += int(sample)
        if route != (expected if sample == "1" else "local"):
            raise ValueError("unexpected route")
        if upstream != {"local": "-", "candidate": "200", "fallback": "502"}[route]:
            raise ValueError("unexpected upstream status")
        groups.setdefault(route, []).append(ns)
    if not 0 < selected < len(rows):
        raise ValueError("need sampled and unsampled traffic in every phase")
    result = {}
    for route, times in groups.items():
        times.sort()
        result[route] = dict(count=len(times), p50_us=times[(len(times)-1)//2] / 1000,
                             p99_us=times[(99*len(times)-1)//100] / 1000)
    return dict(phase=phase, clients_200=len(rows), body_bytes=len(rows)*len(BODY),
                sampled=selected, upstream=dict(Counter(r.split()[2] for r in rows)), routes=result)


def run(nginx, name, cmd, count):
    origin = free_port()
    app = subprocess.Popen([*cmd, str(origin)], stdout=subprocess.DEVNULL)
    try:
        wait_ready(app, origin)
        request(origin, "/")
        with edge(nginx, origin) as (port, flag, log):
            with log.open() as stream:
                for phase in ("baseline", "enabled", "down", "rollback"):
                    if phase == "enabled":
                        flag.touch(exist_ok=False)
                    elif phase == "down":
                        if app.poll() is not None:
                            raise RuntimeError("unexpected application exit")
                        stop(app)
                    elif phase == "rollback":
                        flag.unlink()
                    elapsed = [request(port, PATH) for _ in range(count)]
                    until = time.monotonic() + 2
                    rows = []
                    while len(rows) < count and time.monotonic() < until:
                        line = stream.readline()
                        if line:
                            rows.append(line)
                        else:
                            time.sleep(.001)
                    print(json.dumps(dict(server=name, **summarize(phase, rows, elapsed))), flush=True)
            if len(log.read_text().splitlines()) != 4 * count:
                raise ValueError("unexpected log size")
    finally:
        stop(app)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("nginx", "csharp", "blood", "rattle", "verdict"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.rattle.read_bytes() != args.verdict.read_bytes():
        raise ValueError("native Rattle verdict mismatch")
    files = dict(vars(args), library=args.csharp.with_name("Http11.dll"))
    hashes = {name: sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
    print(json.dumps(dict(sha256=hashes)), flush=True)
    for name, cmd in (("csharp", ["dotnet", args.csharp]), ("blood", [args.blood]), ("rattle", [args.rattle])):
        run(args.nginx, name, cmd, 2000)
    if any(sha256(path.read_bytes()).hexdigest() != hashes[name] for name, path in files.items()):
        raise ValueError("artifact changed")


if __name__ == "__main__":
    main()
