"""Measure server CPU and memory for native Rattle duplex replies on Linux loopback.

Run with python -m bench.rattle.duplex [--trials N] [--requests N]. Each trial starts a
fresh test host, warms it up, times small acknowledged POSTs on fresh connections, then
echoes 16 MiB through one duplex exchange. The peak resident size is read before and after."""
import argparse
import csv
import socket
import subprocess
import sys
import threading
import time

from bench.library import memory, process_clock
from conformance.run import HOST, TIMEOUT, child, equal, read_exact
from tests.library.consumers import request
from tests.library.duplex import CLOSE, FIXED, LAST, chunk, chunked_head, receive
from tests.library.handlers import APPS
from tests.library.outcomes import free_port

SIZE = 16 << 20


def post(address):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"POST", b"/echo", FIXED + CLOSE) + b"a")
        chunked_head(reader, close=True)
        receive(reader, chunk(b"a"), "first record")
        peer.sendall(b"b")
        equal(reader.read(), chunk(b"b") + chunk(b"end:0") + LAST, "rest")


def large(address):
    """Upload and read at the same time. The echo must return every byte."""
    with socket.create_connection(address, 60) as peer, peer.makefile("rb") as reader:
        data = bytes(range(256)) * (SIZE // 256)
        head = request(b"POST", b"/echo", b"Content-Length: %d\r\n" % SIZE + CLOSE)
        sender = threading.Thread(target=peer.sendall, args=(head + data,))
        sender.start()
        chunked_head(reader, close=True)
        echoed = bytearray()
        while size := int(reader.readline(), 16):
            echoed += read_exact(reader, size)
            equal(reader.readline(), b"\r\n", "end of chunk")
        equal(reader.read(), b"\r\n", "end of reply")
        sender.join()
        equal(bytes(echoed) == data + b"end:0", True, "echo")


def trial(count):
    port = free_port()
    address = HOST, port
    with child([*APPS["rattle"][0], "--duplex", str(port), "normal"], port, stdout=subprocess.DEVNULL) as proc:
        for _ in range(200):
            try:
                post(address)
                break
            except ConnectionRefusedError:
                time.sleep(0.05)
        for _ in range(63):
            post(address)
        cpu = process_clock(proc.pid)
        start = cpu()
        for _ in range(count):
            post(address)
        small = cpu() - start
        before = memory(proc.pid, "status", "VmHWM")
        start = cpu()
        large(address)
        return small // count // 1000, before, (cpu() - start) // 1_000_000, memory(proc.pid, "status", "VmHWM")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--requests", type=int, default=128)
    args = parser.parse_args()
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["trial", "requests", "cpu_us_per_post", "peak_kib_before", "echo_16mib_cpu_ms", "peak_kib_after"])
    for index in range(args.trials):
        out.writerow([index + 1, args.requests, *trial(args.requests)])
        sys.stdout.flush()
