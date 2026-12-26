"""One borrowed listener per fresh process, with or without an isolated warmup."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from time import monotonic_ns, process_time_ns

from ..placement import READERS, REPEAT, SERVER, response, timeout

BIN = Path(__file__).parent / "bin/Release/net11.0"
QUEUES = (0, 1, 128)
TRIALS = 5


def order():
    for pos, (arm, reader) in enumerate(REPEAT):
        for queued in QUEUES:
            for trial in range(TRIALS):
                yield pos, reader, "prepare" if arm == "stock" else "direct", queued, trial


def exchange(proc, count):
    port = int(proc.stdout.readline())
    if sorted(os.sched_getaffinity(proc.pid)) != SERVER:
        raise RuntimeError("unexpected listener affinity")
    send = reply = None
    with ExitStack() as stack:
        peers = []
        for index in range(count):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port)))
            peers.append(peer)
            host = b"test" if index else b"head"
            if not index:
                send = monotonic_ns()
            peer.sendall(b"GET / HTTP/1.1\r\nHost: " + host + b"\r\n\r\n")
        armed = monotonic_ns()
        proc.stdin.write("armed\n")
        proc.stdin.flush()
        if peers:
            reply = response(peers[0])
            for peer in peers[1:]:
                response(peer)
            for peer in peers:
                peer.shutdown(socket.SHUT_WR)
        sent = monotonic_ns()
        proc.stdin.write("done\n")
        proc.stdin.flush()
        if proc.stdout.readline() != "drained\n" or any(peer.recv(1) for peer in peers):
            raise ValueError("expected drain and exact EOF")
    closed = monotonic_ns()
    proc.stdin.write("closed\n")
    proc.stdin.flush()
    return dict(send=send, armed=armed, reply=reply, sent=sent, closed=closed)


def trial(point, hashes):
    _, reader, arm, queued, _ = point
    os.sched_setaffinity(0, READERS[reader])
    command = ["taskset", "-c", "0,1", "dotnet", BIN / "Cold.dll", arm, str(queued)]
    client = process_time_ns()
    start = monotonic_ns()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            prep = exchange(proc, 1) if arm == "prepare" else None
            target = exchange(proc, queued)
            client = process_time_ns() - client
            report = json.loads(proc.stdout.readline())
            if proc.wait(timeout=10) or proc.stdout.read():
                raise ValueError("unexpected process exit")
        finally:
            if proc.poll() is None:
                proc.kill()
    for key, events in (("prep", prep), ("target", target)):
        if events:
            times = report[key]
            calls = times.pop("calls")
            times.update(events)
            report[key] = {k: v - start if v is not None else None for k, v in times.items()}
            report[key]["calls"] = calls
    return dict(point=point, client=client, hashes=hashes, **report)


def capture():
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise SystemExit("set DOTNET_PROCESSOR_COUNT=2")
    affinity = os.sched_getaffinity(0)
    if not set(SERVER + READERS["separate"]) <= affinity:
        raise SystemExit("need CPUs 0 to 3")
    hashes = {name: sha256((BIN / name).read_bytes()).hexdigest() for name in ("Cold.dll", "Http11.dll")}
    previous = signal.signal(signal.SIGALRM, timeout)
    try:
        for point in order():
            if point[-1] == 0:
                print(point, file=sys.stderr, flush=True)
            signal.alarm(60)
            row = trial(point, hashes)
            signal.alarm(0)
            print(json.dumps(row, separators=(",", ":")), flush=True)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
        os.sched_setaffinity(0, affinity)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    capture()
