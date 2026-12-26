"""Linux software receive timestamps for a single outstanding response per TCP socket."""
import io
import platform
import socket
import struct
import sys
import time

SO_TIMESTAMPNS_NEW = 64  # Linux x86-64, struct __kernel_timespec
TIMESPEC = struct.Struct("=qq")
SECOND = 1_000_000_000


def clock():
    return time.monotonic_ns(), time.time_ns(), time.monotonic_ns()


def _ns(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected nonnegative integer nanoseconds")
    return value


def _sample(sample):
    if not isinstance(sample, (tuple, list)) or len(sample) != 3:
        raise ValueError("missing clock bracket")
    left, wall, right = map(_ns, sample)
    if left > right:
        raise ValueError("reversed clock bracket")
    return left, wall, right


def offsets(before, after):
    """Assume a constant realtime minus monotonic offset across both samples
    and the receive. Overlapping samples cannot prove that assumption.
    """
    left, wall, right = _sample(before)
    later, now, last = _sample(after)
    if right > later:
        raise ValueError("reversed measurement")
    offset_lo = max(wall - right, now - last)
    offset_hi = min(wall - left, now - later)
    if offset_lo > offset_hi:
        raise ValueError("inconsistent clock offsets")
    return offset_lo, offset_hi


def bounds(before, after, packet, start, end):
    """Clip the clock interval to this response's send and verification."""
    offset_lo, offset_hi = offsets(before, after)
    packet, start, end = map(_ns, (packet, start, end))
    lo, hi = max(start, packet - offset_hi), min(end, packet - offset_lo)
    if lo > hi:
        raise ValueError("receipt outside exchange")
    return lo, hi


def _timestamp(messages, flags):
    if flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC):
        raise ValueError("truncated recvmsg")
    stamps = [data for level, kind, data in messages
              if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPNS_NEW]
    if len(stamps) != 1 or len(stamps[0]) != TIMESPEC.size:
        raise ValueError("expected exactly one receive timestamp")
    seconds, nanos = TIMESPEC.unpack(stamps[0])
    if seconds < 0 or not 0 <= nanos < SECOND:
        raise ValueError("invalid kernel timespec")
    return seconds * SECOND + nanos


class StampedReader(io.RawIOBase):
    """Wrap in io.BufferedReader. The caller owns the socket and its timeout.

    last describes the latest nonempty recvmsg, which can span multiple
    segments. A buffered read may consume earlier data without another syscall.
    """

    def __init__(self, peer):
        super().__init__()
        if sys.platform != "linux" or platform.machine() != "x86_64":
            raise RuntimeError("requires Linux x86-64 socket ABI")
        if not peer.getblocking():
            raise ValueError("expected a blocking socket")
        peer.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS_NEW, 1)
        self.peer = peer
        self.last = None

    def readable(self):
        return True

    def readinto(self, buffer):
        if self.closed:
            raise ValueError("read from closed reader")
        if not buffer:
            return 0
        count, messages, flags, _ = self.peer.recvmsg_into([buffer], socket.CMSG_SPACE(TIMESPEC.size))
        if count:
            self.last = None
            self.last = _timestamp(messages, flags)
        return count
