"""One outstanding request per connection, with fixed due times and no skipped slots."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
from time import monotonic_ns as now, sleep

from ....threadpool.latency.run import setting

WINDOWS = (500, 500, 500, 500, 2000)
LANES = 16
COUNT = LANES * 16
TIMEOUT = 15
MODES = ("plain", "sync", "async", "dedicated")
COUNTERS = ("cpu_ns", "allocated", "rss_start", "rss_end", "rss_peak", "workers")


def order():
    # Each treatment occurs once in each position and follows every other one once.
    for i in range(4):
        for offset in (0, 1, 3, 2):
            yield i + 1, MODES[(i + offset) % 4]


def request(path, close):
    return (b"GET /" + path + b" HTTP/1.1\r\nHost: localhost\r\n"
            + (b"Connection: close\r\n" if close else b"") + b"\r\n")


def send(peer, data, close):
    peer.sendall(data)
    if close:
        peer.shutdown(socket.SHUT_WR)


def verify(peer, body, close):
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = peer.recv(2048)
        if not chunk or len(data) + len(chunk) > 2048:
            raise ValueError("incomplete or oversized reply")
        data.extend(chunk)
    head, rest = bytes(data).split(b"\r\n\r\n", 1)
    status, *fields = head.split(b"\r\n")
    lengths = [v for v in fields if v.lower().startswith(b"content-length:")]
    if (status != b"HTTP/1.1 200 OK" or lengths != [b"Content-Length: %d" % len(body)]
            or any(v.lower().startswith(b"transfer-encoding:") for v in fields)
            or (b"Connection: close" in fields) != close):
        raise ValueError("unexpected reply head")
    while len(rest) < len(body):
        chunk = peer.recv(len(body) - len(rest))
        if not chunk:
            raise ValueError("short body")
        rest += chunk
    if rest != body or (close and peer.recv(1)):
        raise ValueError("body or EOF mismatch")


def lane(peer, index, start, duration, final):
    stamps = []
    for slot in range(index, COUNT, LANES):
        due = start + slot * duration // COUNT
        close = final and slot >= COUNT - LANES
        data = request(b"ping", close)
        remaining = due - now()
        if remaining > 0:
            sleep(remaining / 1e9)
        sent = now()
        send(peer, data, close)
        verify(peer, b"ok", close)
        stamps.append((sent - start, now() - start))
    return stamps


def read(server):
    if not select.select([server.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError("host control pipe")
    return server.stdout.readline().decode("ascii").split()


def expect(server, label, count=0):
    fields = read(server)
    if fields[:1] != [label] or len(fields) != count + 1:
        raise ValueError(f"expected {label}, received {fields}")
    return list(map(int, fields[1:]))


def command(server, word):
    server.stdin.write(f"{word}\n".encode("ascii"))


def batch(server, peers, pool, number, ms):
    final = number == len(WINDOWS)
    arm = now()
    for peer in peers[:2]:
        send(peer, request(b"hold", final), final)
    command(server, "arm")
    ready, = expect(server, "ready", 1)
    observed = now()
    if not arm <= ready <= observed:
        raise ValueError("host clock outside driver bounds")
    start = observed + 25_000_000
    command(server, start)
    pending = [pool.submit(lane, peer, i, start, ms * 1_000_000, final)
               for i, peer in enumerate(peers[2:])]
    released, = expect(server, "released", 1)
    if released > now():
        raise ValueError("release outside driver bounds")
    for peer in peers[:2]:
        verify(peer, b"done", final)
    stamps = [pair for group in zip(*(job.result() for job in pending), strict=True)
              for pair in group]
    command(server, "next")
    expect(server, "next")
    return dict(window_ms=ms, armed_ns=ready - arm, notice_ns=observed - ready,
                release_ns=released - start, stamps=stamps)


def trial(binary, round_number, mode):
    args = ["taskset", "-c", "2,3", "dotnet", binary, mode]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as server:
        try:
            port, = read(server)
            with ExitStack() as stack:
                peers = []
                for _ in range(LANES + 2):
                    peer = stack.enter_context(socket.create_connection(("127.0.0.1", int(port)), TIMEOUT))
                    peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    send(peer, request(b"ping", False), False)
                    verify(peer, b"ok", False)
                    peers.append(peer)
                with ThreadPoolExecutor(max_workers=LANES) as pool:
                    start = now()
                    command(server, "begin")
                    expect(server, "begin")
                    batches = [batch(server, peers, pool, i, ms) for i, ms in enumerate(WINDOWS, 1)]
                    counters = expect(server, "stats", len(COUNTERS))
                    elapsed = now() - start
            command(server, "stop")
            expect(server, "done")
            if server.wait(timeout=TIMEOUT) or server.stdout.read():
                raise ValueError("unclean shutdown")
            return dict(round=round_number, mode=mode, batches=batches, elapsed_ns=elapsed,
                        **dict(zip(COUNTERS, counters, strict=True)))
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
