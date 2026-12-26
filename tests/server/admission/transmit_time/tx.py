"""Linux TCP transmit timestamps for the ordinary loopback workload (#179)."""
import errno
import platform
import socket
import struct
import sys

# Linux x86-64 UAPI: asm-generic/socket.h, net_tstamp.h and errqueue.h.
SO_TIMESTAMPING_NEW = 65
IP_RECVERR = 11
TX_SOFTWARE = 1 << 1
SOFTWARE = 1 << 4
OPT_ID = 1 << 7
OPT_TSONLY = 1 << 11
OPT_ID_TCP = 1 << 16
STAMP = struct.Struct("=6q")  # software, deprecated transformed hardware, raw hardware
ERROR = struct.Struct("=IBBBBII16s")  # sock_extended_err and IPv4 offender
STAMP_KEY = (socket.SOL_SOCKET, SO_TIMESTAMPING_NEW)
ERROR_KEY = (socket.IPPROTO_IP, IP_RECVERR)


def enable(peer):
    """Call once after connect, before sending any application bytes."""
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise RuntimeError("requires the Linux x86-64 socket ABI")
    if (peer.family != socket.AF_INET or peer.type != socket.SOCK_STREAM or
            peer.proto not in (0, socket.IPPROTO_TCP) or
            not peer.getpeername()[0].startswith("127.")):
        raise ValueError("expected an IPv4 loopback TCP peer")
    peer.setsockopt(*STAMP_KEY, TX_SOFTWARE | SOFTWARE | OPT_ID | OPT_TSONLY | OPT_ID_TCP)


def _record(payload, messages, flags, address):
    if payload or address is not None or flags != socket.MSG_ERRQUEUE:
        raise ValueError("expected an untruncated timestamp-only error-queue record")
    fields = {(level, kind): data for level, kind, data in messages}
    if len(messages) != 2 or fields.keys() != {STAMP_KEY, ERROR_KEY}:
        raise ValueError("expected one software stamp and one IPv4 extended error")
    if len(fields[STAMP_KEY]) != STAMP.size or len(fields[ERROR_KEY]) != ERROR.size:
        raise ValueError("incorrect timestamp or extended error size")
    seconds, ns, *hardware = STAMP.unpack(fields[STAMP_KEY])
    if seconds < 0 or not 0 <= ns < 10**9 or (seconds == ns == 0) or any(hardware):
        raise ValueError("missing or invalid software timestamp")
    error, origin, kind, code, pad, info, offset, offender = ERROR.unpack(fields[ERROR_KEY])
    # SO_EE_ORIGIN_TIMESTAMPING=4, SCM_TSTAMP_SND=0. Exclude ACK and
    # scheduler events even if they identify the same final byte.
    if (error, origin, kind, code, pad, info, offender) != (errno.ENOMSG, 4, 0, 0, 0, 0, bytes(16)):
        raise ValueError("unexpected TCP transmit metadata")
    return [offset, seconds * 10**9 + ns]


def drain(peer):
    """Return available [zero-based final byte ID, realtime ns] records in kernel order.

    A single reader owns this socket. An empty queue need not mean a failed
    send. Match IDs to cumulative byte counts across calls, never by position.
    """
    timeout = peer.gettimeout()
    records = []
    try:
        # CPython with a positive timeout polls even with MSG_DONTWAIT.
        peer.setblocking(False)
        while True:
            try:
                record = peer.recvmsg(1, 256, socket.MSG_ERRQUEUE | socket.MSG_DONTWAIT)
            except BlockingIOError:
                return records
            records.append(_record(*record))
    finally:
        peer.settimeout(timeout)
