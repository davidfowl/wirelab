"""Check ordered PUT/GET boundaries and residual memory outside timing."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
from time import monotonic_ns, sleep
from unittest.mock import patch

from comparison.boundary.run import receive
from tests.library.consumers import request
from bench.scale.rattle_active_skew import load, rooms, trial
from bench.scale.rattle_watches.trial import run
from .trial import plan, prior, pins, require

ORDER = ("follow", "lazy", "lazy", "follow")
SIZES = (511, 512, 513, 2047, 2048, 2049, 8193) + (1 << 20,) * 8
PAUSE_MS = 250


def bodies(binary):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    data = bytes(range(256)) * 4096
    cmd = [str(binary), str(port), "8", "512", "4"]
    with run.server(cmd, port) as proc, socket.create_connection(
            ("127.0.0.1", port), timeout=6) as peer, peer.makefile("rb") as reader:
        clock = run.process_clock(proc.pid)
        # Complete a first exchange and wait longer than the 100 ms prompt.
        peer.sendall(request(b"PUT", b"/warm", b"Content-Length: 1\r\n") + b"x")
        receive(reader, 201, b"")
        sleep(PAUSE_MS / 1000)
        samples = []
        for i, size in enumerate(SIZES):
            key = f"/object-{i}".encode()
            fields = f"Content-Length: {size}\r\n".encode()
            body = data[:size]
            put = request(b"PUT", key, fields)
            get = request(b"GET", key, b"X-Padding: " + b"x" * 2200 + b"\r\n")
            payload = put + body + get
            split = size == 2049
            if split:
                # Stop in the body, then finish and pipeline another head.
                cut = len(put) + 1023
                peer.sendall(payload[:cut])
                sleep(PAUSE_MS / 1000)
                payload = payload[cut:]
            t, cpu = monotonic_ns(), clock()
            peer.sendall(payload)
            receive(reader, 201, b"")
            receive(reader, 200, body)
            samples.append([size, split, clock() - cpu, monotonic_ns() - t])
        return samples


def rest(bins, driver, arm):
    # Reuse the unchanged driver. Its final input gate keeps all 1,000
    # sockets live after the reuse pass, until we close the pipe.
    read = load.read_line
    observe = rooms.observe
    samples, maps = [], []
    socket_set = None

    def sample(pid, port, peers, width):
        nonlocal socket_set
        socket_set = (pid, port, peers, width)
        start = monotonic_ns()
        sleep(PAUSE_MS / 1000)
        owners = observe(pid, port, peers, width)
        samples.append([monotonic_ns()-start, run.resident([pid])])
        maps.append(sha256(owners.encode()).hexdigest())
        return owners

    def read_and_sample(client, expected=None):
        line = read(client, expected)
        if expected == f"{load.OPEN}\n".encode():
            sample(*socket_set)
        return line

    with patch.object(rooms, "observe", sample), patch.object(load, "read_line", read_and_sample):
        data = trial.launch(bins, driver, arm+"Spread")
    return dict(samples=samples, maps=maps, owners=data["owners"], reused=data["reused"],
                selected=data["selected"], checked=data["result"]["checked"])


def capture(path, folder, driver):
    prior.setup(driver)
    bins = {arm: folder/arm for arm in ORDER}
    pins.verify(bins)
    with path.open("x") as out:
        for arm in ORDER:
            row = dict(arm=arm, sha256=pins.PINS[arm], driver=load.DRIVER)
            try:
                row["bodies"] = bodies(bins[arm])
                row["rest"] = rest(bins, driver, arm)
            except (OSError, ValueError, AssertionError, RuntimeError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)[:500]
            print(json.dumps(row), file=out, flush=True)
    pins.verify(bins)
    prior.setup(driver)


def replay(lines):
    for arm, line in zip(ORDER, lines, strict=True):
        row = json.loads(line)
        require("failure" not in row, row.get("failure", "launch"))
        require((row["arm"], row["sha256"], row["driver"]) == (arm, pins.PINS[arm], load.DRIVER), "pin")
        for (size, split, cpu, ns), expected in zip(row["bodies"], SIZES, strict=True):
            require(size == expected and split is (size == 2049) and cpu >= 0 and ns > 0, "body")
        rest = row["rest"]
        require(rest["maps"] == [sha256(rest["owners"].encode()).hexdigest()] * 3, "map")
        require(rest["selected"] == load.select_indices(rest["owners"], 4, "spread"), "peers")
        require(rest["reused"] == load.OPEN and rest["checked"] == load.HOT * load.WAVES, "replies")
        require(len(rest["samples"]) == 3 and all(
            ns >= PAUSE_MS * 1_000_000 and kib > 0 for ns, kib in rest["samples"]), "rest")
        large = row["bodies"][-8:]
        print(arm, "PSS KiB", *(kib for _, kib in rest["samples"]),
              "8 MiB each way CPU and wall ms", *(round(sum(x[i] for x in large)/1e6, 3) for i in (2, 3)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2)
    args = parser.parse_args()
    with plan():
        if args.capture:
            capture(args.path, *(p.resolve() for p in args.capture))
        with args.path.open() as stream:
            replay(stream)
