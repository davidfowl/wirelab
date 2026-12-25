"""C# loopback capacity and idle retirement. Write one CSV row per fresh process."""
import argparse
from contextlib import ExitStack
import csv
from http.client import parse_headers
import resource
import select
import socket
import sys
import time

from bench.connection_ceiling.run import SERVERS
from bench.library import memory, process_clock
from tests.interop import server
from tests.library.consumers import request, response

GET = request(b"GET", b"/entered")
COLLECT = request(b"GET", b"/collect")
UPLOAD = request(b"POST", b"/upload", b"Content-Length: 1\r\nExpect: 100-continue\r\n")
# Match the thresholds in tests/library/idle_slots.py.
ADMIT_SECONDS, SETTLE_SECONDS = 1, .3


def exchange(peer, data=GET, expected=b"0"):
    peer.sendall(data)
    with peer.makefile("rb") as reader:
        fields = response(reader, 200, expected)
        assert "Connection" not in fields, fields


def snapshot(pid, peer):
    # Use an existing connection. A fresh /collect client at capacity would
    # itself cause an eviction, changing the population being measured.
    rss = memory(pid, "smaps_rollup", "Rss")
    peer.sendall(COLLECT)
    with peer.makefile("rb") as reader:
        assert reader.readline() == b"HTTP/1.1 200 OK\r\n"
        fields = parse_headers(reader)
        assert "Transfer-Encoding" not in fields and "Connection" not in fields
        size = int(fields["Content-Length"])
        heap = reader.read(size)
        assert len(heap) == size and heap.isdigit()
    return dict(rss_kib=rss, heap_bytes=int(heap), collected_rss_kib=memory(pid, "smaps_rollup", "Rss"))


def retired(peers):
    """Count only clean EOFs. Unexpected bytes and resets fail the run."""
    poller = select.poll()
    for peer in peers:
        poller.register(peer, select.POLLIN)
    ready = {fd for fd, _ in poller.poll(0)}
    closed = {peer for peer in peers if peer.fileno() in ready}
    for peer in closed:
        assert peer.recv(1) == b"", "unexpected bytes after reply"
    return closed


def pressure(peers, connect, active_count):
    # RFC 9110 §10.1.1. Observe body admission on every active socket before
    # queueing a waiter. A successful send alone cannot establish that state.
    active = peers[:active_count]
    for peer in active:
        peer.sendall(UPLOAD)
        with peer.makefile("rb") as reader:
            assert reader.readline() == b"HTTP/1.1 100 Continue\r\n" and reader.readline() == b"\r\n"
    time.sleep(SETTLE_SECONDS)
    assert not retired(peers), "retired before a waiter arrived"
    start = time.monotonic_ns()
    waiter = connect()
    elapsed = time.monotonic_ns() - start
    assert elapsed < ADMIT_SECONDS * 10**9, f"admission took {elapsed} ns"
    time.sleep(SETTLE_SECONDS)
    gone = retired(peers)
    limit = min(32, max(1, (len(peers) - active_count) // 8))
    assert 1 <= len(gone) <= limit, f"{len(gone)} retired for one waiter, limit {limit}"
    assert gone.isdisjoint(active), "evicted a request awaiting its body"
    for peer in active:
        exchange(peer, b"x", b"1")
    kept = [peer for peer in peers if peer not in gone] + [waiter]
    for peer in kept:
        exchange(peer)
    peers[:] = kept
    return dict(admit_ns=elapsed, retired=len(gone), uploads_completed=len(active), reused=len(kept))


def measure(count):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        address = probe.getsockname()
    command = [*SERVERS["C#"], str(address[1]), str(count)]
    with server(command, address[1]) as child, ExitStack() as stack:
        def connect():
            peer = stack.enter_context(socket.create_connection(address, timeout=5))
            exchange(peer)
            return peer

        # Keep the slot array and pending accept costs in both samples. The
        # difference measures filling existing slots, excluding kernel memory.
        low = min(128, count // 2)
        peers = [connect() for _ in range(low)]
        time.sleep(SETTLE_SECONDS)
        before = snapshot(child.pid, peers[0])
        peers.extend(connect() for _ in range(count - low))
        time.sleep(SETTLE_SECONDS)
        after = snapshot(child.pid, peers[0])
        cpu = process_clock(child.pid)
        start, ticks = time.monotonic_ns(), cpu()
        time.sleep(1)
        row = dict(slots=count, baseline_idle=low, acknowledged=len(peers),
                   quiet_wall_ns=time.monotonic_ns() - start, quiet_cpu_ns=cpu() - ticks)
        for key in before:
            row["baseline_" + key] = before[key]
            row["full_" + key] = after[key]
            scale = 1024 if key.endswith("_kib") else 1
            row[key.removesuffix("_kib").removesuffix("_bytes") + "_bytes_per_idle"] = round(
                (after[key] - before[key]) * scale / (count - low), 2)
        row["quiet_retired"] = len(retired(peers))
        assert row["quiet_retired"] == 0, row
        for peer in peers:
            exchange(peer)
        row["idle_reused"] = len(peers)

        for label, active in (("many_idle", 1), ("one_idle", count - 1)):
            peers.extend(connect() for _ in range(count - len(peers)))
            evidence = pressure(peers, connect, active)
            row.update({f"{label}_{k}": v for k, v in evidence.items()})
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connections", type=int, default=10000)
    parser.add_argument("--trials", type=int, default=1)
    args = parser.parse_args()
    if not __debug__ or args.trials < 1 or not 2 <= args.connections <= 16384:
        parser.error("enable assertions, supply positive trials and 2..16384 connections")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    needed = args.connections + 512  # .NET runtime, listener and control descriptors
    if hard != resource.RLIM_INFINITY and hard < needed:
        parser.error(f"need a file descriptor limit of at least {needed}, got {hard}")
    if soft != resource.RLIM_INFINITY and soft < needed:
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
    for trial in range(1, args.trials + 1):
        result = {"trial": trial, **measure(args.connections)}
        if trial == 1:
            output = csv.DictWriter(sys.stdout, result.keys(), lineterminator="\n")
            output.writeheader()
        output.writerow(result)
        sys.stdout.flush()
