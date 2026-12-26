"""Timestamp the final nonempty read of each validated three-byte reply on Linux."""
import io
import socket
from struct import Struct
import time

from bench.library import exchange, PER_CONNECTION, PORTS, TIMEOUT
from bench.paired import run as paired

# Linux x86-64 SO_TIMESTAMPNS_OLD, with 64-bit time_t. No realtime conversion
# on a different ABI. The capture entry point checks the platform.
STAMP = 35
TIMESPEC = Struct("@ll")
NS = 1_000_000_000


def timestamp(aux, flags):
    if flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC):
        raise ValueError("truncated recvmsg")
    stamps = [data for level, kind, data in aux if (level, kind) == (socket.SOL_SOCKET, STAMP)]
    if len(stamps) != 1 or len(stamps[0]) != TIMESPEC.size:
        raise ValueError("expected one complete receive timestamp")
    seconds, ns = TIMESPEC.unpack(stamps[0])
    if not 0 <= ns < NS:
        raise ValueError("invalid nanoseconds")
    return seconds * NS + ns


def clocks():
    lo = time.perf_counter_ns()
    real = time.time_ns()
    return lo, real, time.perf_counter_ns()


class Receiver(io.RawIOBase):
    def __init__(self, peer):
        self.peer = peer
        self.last = None

    def readable(self):
        return True

    def readinto(self, buf):
        n, aux, flags, _ = self.peer.recvmsg_into([buf], socket.CMSG_SPACE(TIMESPEC.size))
        read = clocks()
        if n:
            self.last = timestamp(aux, flags), read
        return n


def split(start, sent, last, end):
    if last is None:
        raise ValueError("no data returned for this request")
    arrival, (read_lo, returned, read_hi) = last
    send_lo, before, send_hi = sent
    # The realtime sample must fall inside each monotonic bracket. Allow
    # 1 us for clock resolution, never repair or discard a negative duration.
    delta = returned - before
    if not read_lo - send_hi - 1000 <= delta <= read_hi - send_lo + 1000:
        raise ValueError("clock disagreement")
    pre = send_lo - start
    wire = arrival - before
    late = returned - arrival
    post = end - send_lo - delta
    if min(pre, wire, late, post) < 0:
        raise ValueError("out-of-order timestamps")
    return end - start, pre, wire, late, post


def drive(rounds, regular, closing):
    samples = []
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORTS["C#"]), TIMEOUT) as peer:
            peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)
            raw = Receiver(peer)
            with io.BufferedReader(raw) as reader:
                for i in range(PER_CONNECTION):
                    last = i == PER_CONNECTION - 1
                    raw.last = None
                    before = int(time.time())
                    sent = clocks()
                    peer.sendall(closing if last else regular)
                    exchange(reader, "C#", before, last)
                    end = time.perf_counter_ns()
                    samples.append(split(start, sent, raw.last, end))
                    start = end
    return samples


def lane(engine, rounds, size):
    global samples
    if (engine, size) != ("C#", 3):
        raise ValueError("expected the three-byte C# case")
    regular = paired.request(b"GET", b"/control/links")
    closing = paired.request(b"GET", b"/control/links", b"Connection: close\r\n")
    paired.ready.wait(timeout=TIMEOUT)
    samples = drive(rounds, regular, closing)
    return [s[0] for s in samples]


def collect(_):
    # All workers rendezvous so each returns its own final measured lane once.
    paired.ready.wait(timeout=TIMEOUT)
    return samples


class TimedPool:
    """Use paired.measure unchanged. Move detailed IPC outside the measured window."""

    def __init__(self, pool):
        self.pool = pool

    def starmap(self, func, args, chunksize):
        if func is not paired.lane:
            raise ValueError("unexpected pool operation")
        return self.pool.starmap(lane, args, chunksize)
