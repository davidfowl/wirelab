"""Inspect managed array lifetimes in a separate .NET process on Linux."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import select
import socket
import subprocess
import time

from bench.library import memory
from bench.recovery import RECOVERY_SECONDS, sockets
from bench.uploads import probe, wave
from tests.interop import port_lock
from tests.library.consumers import EXAMPLES, request, response


def read(proc):
    if not select.select([proc.stdout], [], [], 15)[0]:
        raise TimeoutError("No diagnostic response")
    row = proc.stdout.readline().strip()
    if not row:
        raise RuntimeError(f"Diagnostic process stopped with {proc.poll()}")
    return row


@contextmanager
def diagnostics(command, port):
    with port_lock(port), subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           text=True) as proc:
        try:
            yield proc
            proc.stdin.close()
            if proc.wait(timeout=10):
                raise RuntimeError(f"Exit {proc.returncode}")
        finally:
            if proc.poll() is None:
                proc.kill()


def check_abort(assembly, port, framing, cancel):
    # Wait for a pool event from the incomplete request before triggering
    # cancellation. A completed send does not imply a completed read.
    with diagnostics(["dotnet", str(assembly), "--uploads", str(port)], port) as proc:
        header = read(proc).split(",")

        def snapshot(action):
            print(action, file=proc.stdin, flush=True)
            return dict(zip(header, map(int, read(proc).split(",")), strict=True))

        with socket.create_connection(("127.0.0.1", port), timeout=8) as peer:
            chunked = framing == "chunked"
            field = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: 8388608"
            peer.sendall(request(b"POST", b"/echo", field + b"\r\n") +
                         (b"800000\r\n" if chunked else b"") + bytes(300 * 1024))
            deadline = time.monotonic() + 5
            while True:
                sample = snapshot("sample")
                if sample["rented_bytes"] - sample["returned_bytes"] >= 256 * 1024:
                    break
                assert time.monotonic() < deadline, "no outstanding large rentals"
                time.sleep(0.01)
            if not cancel:
                peer.shutdown(socket.SHUT_WR)
                with peer.makefile("rb") as reader:
                    response(reader, 400, b"")
                    assert reader.read(1) == b""
            final = snapshot("stop")
            assert final["delivered"] == 0, final
            assert final["returned_bytes"] == final["rented_bytes"], final
            print(framing, "cancel" if cancel else "EOF", final["returned_bytes"], "bytes returned")


def measure(assembly, trials):
    port = EXAMPLES["csharp"][1]
    address = "127.0.0.1", port
    with diagnostics(["dotnet", str(assembly), "--uploads", str(port)], port) as proc:
        print("sample,rss_kib," + read(proc))
        probe(address)
        time.sleep(0.1)
        idle = sockets(proc.pid)

        def sample(label, action="sample"):
            print(action, file=proc.stdin, flush=True)
            data = read(proc)
            print(f"{label},{memory(proc.pid, 'smaps_rollup', 'Rss')},{data}", flush=True)
            return list(map(int, data.split(",")))

        sample("start")
        for i in range(1, trials + 1):
            wave(address, proc.pid)
            probe(address)
            deadline = time.monotonic() + RECOVERY_SECONDS
            while sockets(proc.pid) != idle:
                assert time.monotonic() < deadline, "unreleased connections"
                time.sleep(0.01)
            _, delivered, _, rented, returned, *_ = sample(i)
            assert delivered == 4 * i and rented == returned and rented > 0
        sample("collected", "collect")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assembly", type=Path)
    parser.add_argument("--trials", type=int, default=8)
    parser.add_argument("--aborts", action="store_true", help="check partial reads on EOF and listener cancellation")
    args = parser.parse_args()
    if not __debug__ or args.trials < 1:
        parser.error("use positive trials and run without -O")
    if args.aborts:
        for mode in ("fixed", "chunked"):
            for cancel in (False, True):
                check_abort(args.assembly, EXAMPLES["csharp"][1], mode, cancel)
    else:
        measure(args.assembly, args.trials)
