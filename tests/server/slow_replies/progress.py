"""Separate the client clock and kernel delivery in a diagnostic twin of stall."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time

from tests.library import slow_replies as base
from .check import PORTS

# Linux x86-64 old and new timespec have the same layout.
TIMESTAMP = getattr(socket, "SO_TIMESTAMPNS", 35)


def sample(pid):
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(stat[11]) + int(stat[12])


def measure(port, pid, identity):
    clock = time.monotonic_ns
    with ExitStack() as stack:
        peers = [stack.enter_context(base.connect(port, 4096)) for _ in range(5 * base.WORKERS // 2)]
        pair = base.request(b"GET", b"/large") + base.request(b"GET", b"/small")
        before = sample(pid)
        first = clock()
        for peer in peers:
            peer.sendall(pair)
        sent = clock()
        time.sleep(base.PARTED)
        wake = clock()
        with base.connect(port) as fresh:
            connected = clock()
            fresh.setsockopt(socket.SOL_SOCKET, TIMESTAMP, 1)
            at_probe = sample(pid)
            wall = time.time_ns()
            start = clock()
            fresh.sendall(base.request(b"GET", b"/small"))
            submitted = clock()
            # Peek only the first available byte. The normal reader still
            # verifies the entire response. The kernel stamp is CLOCK_REALTIME.
            data, ancillary, flags, _ = fresh.recvmsg(1, socket.CMSG_SPACE(16), socket.MSG_PEEK)
            observed = clock()
            assert data == b"H" and not flags & socket.MSG_CTRUNC
            stamp, = [value for level, kind, value in ancillary
                      if level == socket.SOL_SOCKET and kind == TIMESTAMP]
            seconds, nanos = struct.unpack("=qq", stamp)
            with fresh.makefile("rb") as reader:
                base.reply(reader, 200, base.SMALL)
            end = clock()
            skew = time.time_ns() - wall - (end - start)
            after = sample(pid)
        result = dict(
            burst_ns=sent-first, wake_late_ns=wake-sent-round(base.PARTED*1e9),
            connect_ns=connected-wake, setup_ns=start-connected, send_ns=submitted-start,
            kernel_ns=seconds*10**9+nanos-wall, peek_ns=observed-start, complete_ns=end-start,
            clock_delta_ns=skew, hz=os.sysconf("SC_CLK_TCK"), server_ticks_before=at_probe-before,
            server_ticks_during=after-at_probe)
        result.update(identity, drained=False)
        try:
            base.finish(peers)
            result["drained"] = True
        finally:
            print(json.dumps(result, separators=(",", ":")), flush=True)
        return result


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux" or os.uname().machine != "x86_64":
        sys.exit("requires Linux x86-64 with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=PORTS)
    parser.add_argument("store", type=Path)
    args = parser.parse_args()
    port = PORTS[args.name] + 10
    binary = args.store.resolve()
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    identity = dict(server=args.name, binary=digest, cpus=sorted(os.sched_getaffinity(0)))
    with base.server([str(binary), str(port)], port) as process:
        with base.connect(port) as writer:
            base.exchange(writer, b"PUT", b"/large", base.LARGE, 201, b"")
            base.exchange(writer, b"PUT", b"/small", base.SMALL, 201, b"")
        row = measure(port, process.pid, identity)
    assert hashlib.sha256(binary.read_bytes()).hexdigest() == digest
    assert abs(row["clock_delta_ns"]) < 10**6, "inconclusive clock alignment"
    assert 0 <= row["kernel_ns"] <= row["peek_ns"] + 10**6, "inconclusive kernel timestamp"
    assert row["complete_ns"] < 10**9, "fresh GET missed one second"
