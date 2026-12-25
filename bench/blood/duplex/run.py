"""Check duplex progress under a paused upload. Use --trials for Linux process counters."""
import argparse
from contextlib import ExitStack, contextmanager
import csv
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

SERVER = Path(__file__).resolve().parent / "bin/progress"
TIMEOUT = 6
POST = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 2\r\nConnection: close\r\n\r\n"
STOP = b"GET /stop HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"


def head(reader, status):
    assert reader.readline() == status
    assert reader.readline().startswith(b"Date: ")
    assert reader.readline() == b"Connection: close\r\n"
    if status.startswith(b"HTTP/1.1 200 "):
        assert reader.readline() == b"Transfer-Encoding: chunked\r\n"
    assert reader.readline() == b"\r\n"


@contextmanager
def paused(address):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(POST)
        head(reader, b"HTTP/1.1 200 OK\r\n")
        peer.sendall(b"a")
        assert reader.read(6) == b"1\r\na\r\n"
        yield peer, reader


def drive(address, count):
    for _ in range(count):
        with paused(address) as (peer, reader):
            peer.sendall(b"b")
            peer.shutdown(socket.SHUT_WR)
            assert reader.read() == b"1\r\nb\r\n0\r\n\r\n"


def measure(address, pid, count):
    from bench.library import memory, process_clock

    cpu = process_clock(pid)
    start_cpu = cpu()
    start = time.perf_counter_ns()
    drive(address, count)
    wall_ns = time.perf_counter_ns() - start
    cpu_ns = cpu() - start_cpu
    rss = memory(pid, "smaps_rollup", "Rss")
    assert min(wall_ns, cpu_ns, rss) > 0
    return wall_ns, cpu_ns, rss


def trial(held, count):
    with subprocess.Popen([SERVER], stdout=subprocess.PIPE) as proc, ExitStack() as stack:
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("listener startup")
        address = "127.0.0.1", int(proc.stdout.readline())
        if held:
            _, stalled = stack.enter_context(paused(address))
        warmup = 64 if count else 1
        drive(address, warmup)
        sample = measure(address, proc.pid, count) if count else None
        # Stop on the second worker. The first is still waiting for byte two.
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(STOP)
            peer.shutdown(socket.SHUT_WR)
            head(reader, b"HTTP/1.1 204 \r\n")
            assert reader.read() == b""
        if held:
            assert stalled.read() == b"", "cancelled upload published a terminal chunk or second reply"
        assert proc.wait(timeout=TIMEOUT) == 0
        outcome = "expired" if held else "drained"
        expected = f"{outcome} {warmup + count + 1} {held}\n".encode()
        observed = proc.stdout.read()
        assert observed == expected, (expected, observed)
        return sample


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=0, help="pairs of fresh server processes")
    parser.add_argument("--requests", type=int, default=128, help="measured POSTs per process")
    args = parser.parse_args()
    if not __debug__ or args.trials < 0 or args.requests < 1:
        parser.error("enable assertions, use nonnegative trials and positive request counts")
    if not args.trials:
        trial(0, 0)
        trial(1, 0)
        print("Duplex peer progressed. Idle stop drained. Stalled upload cancelled without a terminal chunk.")
    else:
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(["trial", "paused", "requests", "wall_ns", "cpu_ns", "rss_kib"])
        for index in range(args.trials):
            for held in ((1, 0) if index % 2 else (0, 1)):
                out.writerow([index + 1, held, args.requests, *trial(held, args.requests)])
                sys.stdout.flush()
