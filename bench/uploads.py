"""Linux loopback measurements for four overlapping buffered echo requests."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import sys
import time

from bench.library import memory, process_clock
from bench.recovery import LARGE, QUIET_SECONDS, RECOVERY_SECONDS, probe, sockets
from comparison.boundary.run import receive
from tests.interop import server
from tests.library.consumers import EXAMPLES, request, response
from tests.library.isolation import FINAL, connect, finish

# 2 fixed and 2 chunked uploads, each 8 MiB. With default options they
# reserve 2 * 8 + 2 * 16 MiB. Hold each one byte short of the content.
SIZE = len(LARGE)
FIXED = b"Content-Length: %d\r\n" % SIZE
CHUNKED = b"Transfer-Encoding: chunked\r\n"
EXPECT = b"Expect: 100-continue\r\n"


def wave(address, pid):
    with ExitStack() as stack:
        held = []
        for i, framing in enumerate((FIXED, CHUNKED, FIXED, CHUNKED)):
            peer, reader = connect(stack, address)
            peer.sendall(request(b"POST", b"/echo", framing + EXPECT))
            receive(reader, 100, b"")
            if framing == CHUNKED:
                peer.sendall(b"%x\r\n" % SIZE)
            peer.sendall(bytes([i]) + LARGE[1:-1])
            held.append((peer, reader, framing))
        probe(address)
        time.sleep(QUIET_SECONDS)
        paused = memory(pid, "smaps_rollup", "Rss")
        for peer, _, framing in held:
            end = b"\r\n0\r\n\r\n" if framing == CHUNKED else b""
            peer.sendall(LARGE[-1:] + end + FINAL)
            peer.shutdown(socket.SHUT_WR)
        for i, (_, reader, _) in enumerate(held):
            response(reader, 200, bytes([i]) + LARGE[1:])
            finish(reader)
    return paused


def measure(name, trials, example=None):
    command, port = EXAMPLES[name]
    if example is not None:
        command = ["dotnet", str(example)]
    if name == "rattle":
        binary = Path(command[0])
        assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
    address = ("127.0.0.1", port)
    with server(command + [str(port)], port) as proc:
        pid = proc.pid
        cpu = process_clock(pid)
        probe(address)
        time.sleep(QUIET_SECONDS)
        idle = sockets(pid)
        for trial in range(1, trials + 1):
            before = memory(pid, "smaps_rollup", "Rss")
            start = cpu()
            paused = wave(address, pid)
            probe(address)
            elapsed = cpu() - start
            deadline = time.monotonic() + RECOVERY_SECONDS
            while sockets(pid) != idle:
                assert time.monotonic() < deadline, "socket count did not recover"
                time.sleep(0.01)
            yield dict(server=name, trial=trial, cpu_ms=round(elapsed / 1e6, 3),
                       start_kib=before, paused_kib=paused, end_kib=memory(pid, "smaps_rollup", "Rss"),
                       hwm_kib=memory(pid, "status", "VmHWM"), idle_sockets=idle, end_sockets=sockets(pid))


def compare(baseline, pairs, trials):
    builds = [("before", baseline), ("after", None)]
    for pair in range(1, pairs + 1):
        for build, example in builds:
            for row in measure("csharp", trials, example):
                yield dict(pair=pair, build=build, **row)
        builds.reverse()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--compare-csharp", type=Path, metavar="BASELINE_EXAMPLE_DLL",
                        help="alternate fresh processes of the baseline and current .NET examples")
    parser.add_argument("--pairs", type=int, default=4)
    args = parser.parse_args()
    if not __debug__ or min(args.trials, args.pairs) < 1:
        parser.error("use positive trials and run without -O")
    if args.compare_csharp:
        rows = compare(args.compare_csharp, args.pairs, args.trials)
    else:
        rows = (row for name in EXAMPLES for row in measure(name, args.trials))
    writer = None
    for row in rows:
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
