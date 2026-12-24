"""Replay the captured prefix of a timed-out batch around an independent PUT."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from comparison.boundary.run import PORTS, TIMEOUT, programs, read, read_length
from conformance.pipeline_pressure import exchange
from tests.interop import server
from tests.library.consumers import request
from tests.library.handoff import CLIENTS, RATTLE


def control(port, method, target, value):
    # Both versions have the same length. Observe the actual bytes as well
    # as status, independently of the old connection.
    fields = b"Connection: close\r\n"
    body = b""
    if method == b"PUT":
        fields += f"Content-Length: {len(value)}\r\n".encode()
        body = value
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer:
        peer.sendall(request(method, target, fields) + body)
        status, data, _ = read(peer)
        if method == b"PUT":
            if status not in (201, 204):
                raise ValueError(f"PUT returned {status}")
        elif status != 200 or data != value:
            raise ValueError(f"control read returned {status}, {data[:16]!r}")


def replay(engine, port, row, image, host, delayed):
    control(port, b"PUT", b"/0", b"old")
    control(port, b"GET", b"/0", b"old")
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        # Split the original byte sequence exactly where the observer
        # sampled the old receive queue on seeing the fresh GET.
        peer.sendall(image[:row.visible])
        read_length(reader, engine, 200, b"one", head=True)
        # Repeat the independent GET observed by the pressure harness.
        # Wait for its reply before allowing the older GET to finish.
        with socket.create_connection(("127.0.0.1", port), TIMEOUT) as fresh:
            fresh.sendall(b"GET /fresh" + host)
            if read(fresh)[:2] != (200, b"ok"):
                raise ValueError("fresh query failed")
        if delayed:
            control(port, b"PUT", b"/0", b"new")
        peer.sendall(image[row.visible:])
        expected = b"new" if delayed else b"old"
        read_length(reader, engine, 200, expected)
        if not delayed:
            control(port, b"PUT", b"/0", b"new")
        control(port, b"GET", b"/0", b"new")
        return expected.decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--go-origin", type=Path)
    args = parser.parse_args()
    if bool(args.nginx) != bool(args.go_origin):
        parser.error("include both --nginx and --go-origin to add the four reference engines")
    if not __debug__:
        parser.error("run with Python assertions enabled")
    for binary in (RATTLE, RATTLE.with_name("store")):
        if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
            raise ValueError(f"native verdict mismatch for {binary}")
    traces = {}
    for name, client in CLIENTS.items():
        def save(row, data, host):
            if row.heads_visible != 1 or row.heads_received != 2:
                raise ValueError(f"required one-to-two head trace was not observed for {name}: {row}")
            traces[name] = row, data, host
            print(json.dumps(dict(client=name, host=host.decode("ascii"),
                                  sha256=hashlib.sha256(data).hexdigest(), **asdict(row))))
        exchange([*client, "--pipeline-pressure"], "stopped", save)
    with tempfile.TemporaryDirectory() as work:
        for engine, command in programs(Path(work), args.go_origin, args.nginx).items():
            port = PORTS[engine]
            with server(command, port):
                control(port, b"PUT", b"/first", b"one")
                control(port, b"PUT", b"/fresh", b"ok")
                for name, trace in traces.items():
                    before = replay(engine, port, *trace, False)
                    after = replay(engine, port, *trace, True)
                    print(json.dumps(dict(client=name, engine=engine, before=before, after=after)))


if __name__ == "__main__":
    main()
