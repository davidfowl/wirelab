"""Measure Linux client CPU and RSS between an Expect grant and the final response."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import socket
import subprocess
import sys

from bench.library import memory, process_clock
from conformance.source import Case, receive, SUCCESS
from tests.library.clients import STREAMING


def measure(command, case, body, expected):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        port = listener.getsockname()[1]
        framing = (f"Content-Length: {case.length}" if case.length is not None
                   else "Transfer-Encoding: chunked")
        head = (f"POST /echo HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Expect: 100-continue\r\n{framing}\r\n\r\n").encode()
        length = "-" if case.length is None else str(case.length)
        args = ["--source", str(port), length, str(case.limit), str(case.size), str(case.width), "1"]
        with subprocess.Popen([*command, *args], stdout=subprocess.PIPE) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(10)
                    receive(peer, head)
                    clock = process_clock(proc.pid)
                    before = memory(proc.pid, "smaps_rollup", "Rss")
                    start = clock()
                    peer.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
                    receive(peer, body)
                    cpu = clock() - start
                    after = memory(proc.pid, "smaps_rollup", "Rss")
                    peak = memory(proc.pid, "status", "VmHWM")
                    peer.sendall(SUCCESS)
                    if peer.recv(1):
                        raise ValueError("Extra request bytes")
                data, _ = proc.communicate(timeout=10)
                if proc.returncode or data != (expected + "\n").encode():
                    raise ValueError(f"Unexpected client result {data!r}")
                return cpu, before, after, peak
            finally:
                if proc.poll() is None:
                    proc.kill()


def record_adapters():
    paths = [Path(command[-1]) for command in STREAMING.values()]
    paths.append(paths[0].with_name("Http11.dll"))
    for path in paths:
        if path.name == "handler_checks" and path.read_bytes() != path.with_suffix(".verdict").read_bytes():
            raise ValueError("Rattle executable differs from verdict")
        print(sha256(path.read_bytes()).hexdigest(), path, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("positive trial count required")
    record_adapters()
    report = csv.writer(sys.stdout, lineterminator="\n")
    report.writerow(["size", "framing", "trial", "client", "cpu_ns", "before_kib", "after_kib", "hwm_kib"])
    clients = list(STREAMING.items())
    for size in (65536, 4194304):
        for length in (size, None):
            case = Case(length, size, size, 4093, True)
            _, body, expected = case.oracle(0)
            for trial in range(args.trials):
                clients = clients[1:] + clients[:1]
                for name, command in clients:
                    row = measure(command, case, body, expected)
                    report.writerow([size, "fixed" if length else "chunked", trial + 1, name, *row])


if __name__ == "__main__":
    main()
