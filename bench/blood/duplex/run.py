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

from tests.server.duplex.blood.run import closing_exchange, listener

SERVER = Path(__file__).resolve().parent / "bin/progress"
TIMEOUT = 6
POST = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 2\r\nConnection: close\r\n\r\n"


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


def control(address, path):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(f"GET /{path} HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n".encode("ascii"))
        peer.shutdown(socket.SHUT_WR)
        head(reader, b"HTTP/1.1 204 \r\n")
        assert reader.read() == b""


def overlap(address, mode):
    # A drain-first implementation never sends the first chunk. A write-first
    # implementation fills its send queue while this client is still uploading.
    size = 8 * 1024 * 1024
    blocked = mode == "blocked"
    length = 2 if blocked else size
    route = "blocked" if blocked else "overlap"
    header = f"POST /{route} HTTP/1.1\r\nHost: test\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
    with socket.socket() as peer:
        peer.settimeout(TIMEOUT)
        for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
            peer.setsockopt(socket.SOL_SOCKET, option, 131072)
        peer.connect(address)
        with peer.makefile("rb") as reader:
            peer.sendall(header.encode("ascii") + (b"ab" if blocked else b""))
            head(reader, b"HTTP/1.1 200 OK\r\n")
            if blocked:
                # Leave the receive window full until ended reports ResponseTimeout.
                drive(address, 1)
                control(address, "timeout")
            assert reader.readline() == f"{size:x}\r\n".encode("ascii")
            assert reader.read(1) == b"x"
            if mode == "incomplete":
                # RFC 9112 §8. Stop reading until the failed drain retires
                # its writer, well before the normal 30 s deadline.
                peer.shutdown(socket.SHUT_WR)
                control(address, "rejected")
            if blocked or mode == "incomplete":
                prefix = reader.read()
                assert len(prefix) < size - 1 and prefix == b"x" * len(prefix), (
                    "expected only a partial chunk, no terminator or second status", len(prefix), prefix[-64:])
                return
            peer.sendall(b"y" * size)
            peer.shutdown(socket.SHUT_WR)
            assert reader.read(size - 1) == b"x" * (size - 1)
            assert reader.read() == b"\r\n0\r\n\r\n"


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


def capacity():
    # As in evidence/check-blood-threads.py, RLIMIT_NPROC=64 gives
    # PoolTasks 14 carriers, of which 10 are available to the listener.
    import resource

    def lower():
        resource.setrlimit(resource.RLIMIT_NPROC, (64, resource.getrlimit(resource.RLIMIT_NPROC)[1]))

    with subprocess.Popen([SERVER, "fits"], stdout=subprocess.PIPE, preexec_fn=lower) as proc, ExitStack() as stack:
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("limited listener startup")
        address = "127.0.0.1", int(proc.stdout.readline())
        peers = [stack.enter_context(paused(address)) for _ in range(5)]
        for peer, reader in peers:
            peer.sendall(b"b")
            peer.shutdown(socket.SHUT_WR)
            assert reader.read() == b"1\r\nb\r\n0\r\n\r\n"
        control(address, "stop")
        assert proc.wait(timeout=TIMEOUT) == 0 and proc.stdout.read() == b"drained 6 0\n"
    refused = subprocess.run([SERVER, "excess"], capture_output=True, preexec_fn=lower, timeout=TIMEOUT)
    assert refused.returncode != 0 and b"workers" in refused.stderr, refused


def trial(held, count, *, mode=None):
    command = [SERVER, mode] if mode else [SERVER]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc, ExitStack() as stack:
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("listener startup")
        address = "127.0.0.1", int(proc.stdout.readline())
        if held:
            _, stalled = stack.enter_context(paused(address))
        warmup = 64 if count else 1
        if mode:
            overlap(address, mode)
        else:
            drive(address, warmup)
        sample = measure(address, proc.pid, count) if count else None
        control(address, "stop")
        if held:
            assert stalled.read() == b"", "cancelled upload published a terminal chunk or second reply"
        assert proc.wait(timeout=TIMEOUT) == 0
        outcome = "expired" if held else "drained"
        expected = f"{outcome} {warmup + count + 1} {held}\n".encode()
        if mode == "blocked":
            # Completed exchanges are the independent echo, timeout check and stop.
            expected = b"ResponseTimeout 1\ndrained 3 0\n"
        if mode == "incomplete":
            expected = b"Rejected 1\ndrained 2 0\n"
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
        # The listener forks a writer for a and uses a standalone write for b.
        with listener([SERVER]) as (proc, address):
            for version in (b"1.0", b"1.1"):
                closing_exchange(address, version)
            control(address, "stop")
            assert proc.wait(timeout=TIMEOUT) == 0 and proc.stdout.read() == b"drained 3 0\n"
        print("Paired and standalone writes followed the framing of each closing response.")
        if sys.platform == "linux":
            capacity()
            print("Five duplex workers fit ten listener carriers. A sixth was refused.")
        trial(0, 0)
        trial(1, 0)
        trial(0, 0, mode="overlap")
        print("Drained 8 MiB while sending an 8 MiB chunk with a waiting peer.")
        trial(0, 0, mode="blocked")
        print("A second client completed before the blocked write expired without a terminal chunk.")
        trial(0, 0, mode="incomplete")
        print("Early upload EOF cancelled the pending writer before the peer drained the partial chunk.")
        print("Duplex peer progressed. Idle stop drained. Stalled upload cancelled without a terminal chunk.")
    else:
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(["trial", "paused", "requests", "wall_ns", "cpu_ns", "rss_kib"])
        for index in range(args.trials):
            for held in ((1, 0) if index % 2 else (0, 1)):
                out.writerow([index + 1, held, args.requests, *trial(held, args.requests)])
                sys.stdout.flush()
