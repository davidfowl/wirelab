"""Sample Linux server CPU and RSS while draining a request on loopback."""
import argparse
import csv
import socket
import subprocess
import sys

from bench.library import memory, process_clock
from bench.sources import record_adapters
from conformance.request_body import NEXT, event, expect_event, response
from tests.library.clients import STREAMING


def measure(command, size, chunked):
    framing = "Transfer-Encoding: chunked" if chunked else f"Content-Length: {size}"
    head = (f"POST / HTTP/1.1\r\nHost: test\r\nExpect: 100-continue\r\n{framing}\r\n\r\n").encode()
    tail = b"b" * (size - 1)
    if chunked:
        tail = f"\r\n{len(tail):x}\r\n".encode() + tail + b"\r\n0\r\n\r\n"
    with subprocess.Popen([*command, "--request-body", "drain"], bufsize=0, stdout=subprocess.PIPE) as proc:
        try:
            port = int(event(proc))
            with socket.create_connection(("127.0.0.1", port), timeout=8) as sock, sock.makefile("rb") as reader:
                sock.sendall(head)
                response(reader, 100)
                expect_event(proc, "head")
                sock.sendall(b"1\r\na" if chunked else b"a")
                expect_event(proc, "first")
                clock = process_clock(proc.pid)
                before = memory(proc.pid, "smaps_rollup", "Rss")
                start = clock()
                sock.sendall(tail)
                expect_event(proc, "complete 0")
                response(reader, 200)
                cpu = clock() - start
                after = memory(proc.pid, "smaps_rollup", "Rss")
                peak = memory(proc.pid, "status", "VmHWM")
                sock.sendall(NEXT)
                expect_event(proc, "next")
                response(reader, 204, True)
                if reader.read(1):
                    raise ValueError("Extra response bytes")
            extra, _ = proc.communicate(timeout=8)
            if proc.returncode or extra:
                raise ValueError(f"Unexpected application result {proc.returncode}, {extra!r}")
            return cpu, before, after, peak
        finally:
            if proc.poll() is None:
                proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("positive trial count required")
    record_adapters()
    report = csv.writer(sys.stdout, lineterminator="\n")
    report.writerow(["size", "framing", "trial", "server", "cpu_ns", "before_kib", "after_kib", "hwm_kib"])
    servers = list(STREAMING.items())
    for size in (65536, 1048576):
        for chunked in (False, True):
            for trial in range(args.trials):
                servers = servers[1:] + servers[:1]
                for name, command in servers:
                    row = measure(command, size, chunked)
                    report.writerow([size, "chunked" if chunked else "fixed", trial + 1, name, *row])


if __name__ == "__main__":
    main()
