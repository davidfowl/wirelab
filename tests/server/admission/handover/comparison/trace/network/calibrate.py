"""Measure both ways on the same isolated Linux loopback as the TCP test."""
import json
import socket
from statistics import median
import struct
import sys
import time

SAMPLES = 12
MS = 1_000_000
# Linux x86-64 includes a native timespec. Older Python omits the constant.
TIMESTAMP = getattr(socket, "SO_TIMESTAMPNS", 35)
STAMP = struct.Struct("@ll")


def packet(sender, receiver, payload):
    # SO_TIMESTAMPNS uses CLOCK_REALTIME. Bracket both reads with the
    # monotonic clock to reject a visible wall clock step during a sample.
    outer = time.monotonic_ns()
    start = time.time_ns()
    inner = time.monotonic_ns()
    if sender.send(payload) != len(payload):
        raise ValueError("short UDP send")
    body, ancillary, flags, _ = receiver.recvmsg(len(payload), socket.CMSG_SPACE(STAMP.size))
    last = time.monotonic_ns()
    end = time.time_ns()
    elapsed = end - start
    if not last - inner <= elapsed <= time.monotonic_ns() - outer:
        raise ValueError("inconsistent clock samples")
    if body != payload or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        raise ValueError("incomplete UDP sample")
    stamps = [raw for level, kind, raw in ancillary
              if level == socket.SOL_SOCKET and kind == TIMESTAMP]
    if len(stamps) != 1 or len(stamps[0]) != STAMP.size:
        raise ValueError("expected one kernel receive timestamp")
    seconds, ns = STAMP.unpack(stamps[0])
    arrival = seconds * 1_000_000_000 + ns - start
    if not 0 <= arrival <= elapsed:
        raise ValueError("kernel timestamp outside exchange")
    return [arrival, elapsed]


def measure():
    """Each pair is ns from before send to kernel RX and to recvmsg return."""
    if sys.platform != "linux" or STAMP.size != 16:
        raise RuntimeError("requires 64-bit Linux timespec")
    data = {"out": [], "back": []}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as a, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b:
        for peer in (a, b):
            peer.bind(("127.0.0.1", 0))
            peer.settimeout(2)
            peer.setsockopt(socket.SOL_SOCKET, TIMESTAMP, 1)
        a.connect(b.getsockname())
        b.connect(a.getsockname())
        for i in range(SAMPLES):
            data["out"].append(packet(a, b, bytes([0, i])))
            data["back"].append(packet(b, a, bytes([1, i])))
    return data


def validate(data, delayed=True):
    """Check the kernel marker, never substitute a late application read."""
    if not isinstance(data, dict) or data.keys() != {"out", "back"}:
        raise ValueError("need both loopback directions")
    medians = {}
    for direction, samples in data.items():
        if not isinstance(samples, list) or len(samples) != SAMPLES:
            raise ValueError("wrong sample count")
        for pair in samples:
            if (not isinstance(pair, list) or len(pair) != 2 or
                    any(type(x) is not int for x in pair) or not 0 <= pair[0] <= pair[1]):
                raise ValueError("invalid arrival or observation")
        times = [pair[0] for pair in samples]
        medians[direction] = median(times)
        # A kernel stamping before the queue can show an early arrival
        # despite a late recvmsg. Reject that calibration, retain the data.
        if delayed:
            if min(times) < 9 * MS or medians[direction] > 20 * MS:
                raise ValueError(f"{direction} inconsistent with 10 ms delay")
        elif medians[direction] >= 5 * MS:
            raise ValueError(f"{direction} slow undelayed control")
    return medians


if __name__ == "__main__":
    print(json.dumps(measure(), separators=(",", ":")))
