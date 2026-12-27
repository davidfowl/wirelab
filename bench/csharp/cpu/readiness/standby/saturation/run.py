"""Exercise a fully occupied blocking dependency and release it over HTTP."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
from time import sleep

from ...mixed.run import (COUNT, LANES, TIMEOUT, command, expect, now, read, request,
                          send, setting)
from ..run import snapshot

OWNERS = 32
WINDOW_NS = 500_000_000
ROUNDS = 64
ORDER = ("eager", "demand", "demand", "eager")
# Each connection has 16 exchanges per window. Retire below the server's
# 100-request limit even when the first group also carries a warmup.
RENEW = 6


def busy(slot, turn):
    return (turn + slot // LANES + slot % LANES) % 2 == 1


def verify(peer, code, body, close):
    data = bytearray()
    while b"\r\n\r\n" not in data:
        part = peer.recv(2048)
        if not part or len(data) + len(part) > 2048:
            raise ValueError("missing response head")
        data.extend(part)
    head, rest = bytes(data).split(b"\r\n\r\n", 1)
    status, *fields = head.split(b"\r\n")
    if not status.startswith(b"HTTP/1.1 %d " % code):
        raise ValueError(f"expected HTTP {code}")
    # RFC 9110 §8.6 forbids Content-Length on the 204 release reply.
    expected = [] if code == 204 else [b"Content-Length: %d" % len(body)]
    actual = [f for f in fields if f.lower().startswith(b"content-length:")]
    if (actual != expected or any(f.lower().startswith(b"transfer-encoding:") for f in fields)
            or (b"Connection: close" in fields) != close):
        raise ValueError("unexpected length or connection policy")
    while len(rest) < len(body):
        part = peer.recv(len(body) - len(rest))
        if not part:
            raise ValueError("short response body")
        rest += part
    if rest != body or (close and peer.recv(1)):
        raise ValueError("unexpected response bytes")


def lane(peer, index, turn, start, retire):
    stamps = []
    for slot in range(index, COUNT, LANES):
        rejected = busy(slot, turn)
        close = retire and slot >= COUNT - LANES
        data = request(b"work" if rejected else b"health", close)
        remaining = start + slot * WINDOW_NS // COUNT - now()
        if remaining > 0:
            sleep(remaining / 1e9)
        sent = now()
        send(peer, data, close)
        verify(peer, 503 if rejected else 200, b"busy" if rejected else b"ok", close)
        stamps.append((sent - start, now() - start))
    return stamps


def batch(server, pool, owners, control, probes, turn, final):
    command(server, "run")
    expect(server, "run")
    arm = now()
    for peer in owners:
        send(peer, request(b"work", final), final)
    command(server, "arm")
    ready, = expect(server, "ready", 1)
    observed = now()
    if not arm <= ready <= observed:
        raise ValueError("server clock outside driver interval")
    start = observed + 25_000_000
    retire = final or turn % RENEW == 0
    jobs = [pool.submit(lane, p, i, turn, start, retire) for i, p in enumerate(probes)]
    stamps = [pair for group in zip(*(job.result() for job in jobs), strict=True) for pair in group]
    # Wait out the planned window even when the last ping finishes early.
    remaining = start + WINDOW_NS - now()
    if remaining > 0:
        sleep(remaining / 1e9)
    if select.select(owners, [], [], 0)[0]:
        raise ValueError("owner replied before release")
    data = (b"POST /release HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n"
            + (b"Connection: close\r\n" if final else b"") + b"\r\n")
    release = now()
    send(control, data, final)
    verify(control, 204, b"", final)
    ack = now()
    for peer in owners:
        verify(peer, 200, b"done", final)
    drained = now()
    command(server, "next")
    cpu, allocated = expect(server, "cost", 2)
    return dict(arm=ready - arm, notice=observed - ready, stamps=stamps, release=release - start,
                ack=ack - release, drain=drained - release, cpu=cpu, allocated=allocated,
                sample=snapshot(server))


def trial(binary, mode, rounds):
    args = ["taskset", "-c", "2,3", "dotnet", binary, mode, str(OWNERS), "saturation", str(rounds)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as server:
        try:
            port, = read(server)

            def connect(stack):
                sock = stack.enter_context(socket.create_connection(("127.0.0.1", int(port)), TIMEOUT))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return sock

            with ExitStack() as fixed, ExitStack() as rotating, ThreadPoolExecutor(LANES) as pool:
                owners = [connect(fixed) for _ in range(OWNERS)]
                control = connect(fixed)
                probes = [connect(rotating) for _ in range(LANES)]
                for peer in [*owners, control, *probes]:
                    send(peer, request(b"health", False), False)
                    verify(peer, 200, b"ok", False)
                command(server, "begin")
                before = snapshot(server)
                start = now()
                batches = []
                for turn in range(1, rounds + 1):
                    if turn > 1 and (turn - 1) % RENEW == 0:
                        rotating.close()
                        probes = [connect(rotating) for _ in range(LANES)]
                    batches.append(batch(server, pool, owners, control, probes, turn, turn == rounds))
                elapsed = now() - start
            command(server, "stop")
            expect(server, "done")
            if server.wait(timeout=TIMEOUT) or server.stdout.read():
                raise ValueError("unclean shutdown")
            return dict(mode=mode, warm=before, elapsed=elapsed, batches=batches)
        finally:
            if server.poll() is None:
                server.kill()


if __name__ == "__main__":
    if os.sched_getaffinity(0) != {0, 1}:
        raise ValueError("pin the client to CPUs 0,1")
    with setting("default"):
        for mode in ORDER:
            print(mode, file=sys.stderr, flush=True)
            result = trial(Path(sys.argv[1]), mode, ROUNDS)
            print(json.dumps(result, separators=(",", ":")), flush=True)
