"""Exercise the disposable echo probes at the initial receive-window boundary."""
import argparse
import os
from pathlib import Path
import select
import socket
import time

from bench.library import exchange
from ...capacity.run import child, sample
from ...run import TIMEOUT, answer
from ..check import BODY, GET

WINDOW = 512
LAST = GET[:-2] + b"Connection: close\r\n\r\n"


def cases():
    # Zero-based CR offset. With a full 512-byte read, offset 511 leaves
    # the LF for the next read. Start each case on a fresh connection.
    prefix = GET[:-2] + b"X-Pad: "
    for cr in (511, 512, 513, 8192):
        head = prefix + b"a" * (cr - len(prefix)) + b"\r\n\r\n"
        yield head[:WINDOW], head[WINDOW:], BODY

    # Span both the small window and the 8 KiB window. The diagnostic
    # handler returns the decoded request body, not a fixed test payload.
    data = bytes(range(251)) * 37
    post = b"POST /echo HTTP/1.1\r\nHost: localhost\r\n"
    fixed = post + f"Content-Length: {len(data)}\r\n\r\n".encode() + data
    yield fixed[:WINDOW], fixed[WINDOW:], data

    def chunk(part):
        return f"{len(part):x}\r\n".encode() + part + b"\r\n"

    chunks = post + b"Transfer-Encoding: chunked\r\n\r\n"
    first = chunk(data[:513])
    yield chunks + first[:-1], first[-1:] + chunk(data[513:]) + b"0\r\n\r\n", data


def check(dll):
    with child(sorted(os.sched_getaffinity(0)), "dotnet", dll, str(len(BODY))) as server:
        address = ("127.0.0.1", int(answer(server)))
        for number, (prefix, suffix, expected) in enumerate(cases(), 1):
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                before = int(time.time())
                peer.sendall(prefix)
                # TCP may coalesce the writes. Never infer server read sizes.
                if select.select([peer], [], [], .025)[0]:
                    raise ValueError(f"case {number} replied or closed before the suffix")
                peer.sendall(suffix + LAST)
                exchange(reader, "C#", before, False, expected)
                exchange(reader, "C#", before, True, BODY)
            sample(server, 2 * number)
        server.stdin.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="directory containing stock and adaptive echo builds")
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    for kind in ("stock", "adaptive"):
        check(args.work / kind / "publish/Probe.dll")
        print(kind, "four field boundaries, two uploads and six same-socket GETs passed")
