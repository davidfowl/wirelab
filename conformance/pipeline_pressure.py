"""Observe a public HTTP/1.1 client with a real Linux TCP send queue."""
import argparse
from dataclasses import asdict, dataclass
import json
import select
import socket
import struct
import subprocess
import sys
import time

# Linux uapi/linux/sockios.h, bytes queued but not yet sent to the peer.
SIOCOUTQNSD = 0x894B
WINDOW = 2048
SEND_BUFFER = 4096
MSS = 1024
DEADLINE_MS = 600
RESUME_MS = 4000
GUARD = 10
COUNT = 9
FINAL = b"HTTP/1.1 204 No Content\r\n\r\n"
CLOSE = b"HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n"
MODES = ("stopped", "slow", "resume")


@dataclass(frozen=True)
class Observation:
    mode: str
    limit_ms: int
    elapsed_us: int
    queued: int
    drained: int
    visible: int
    received: int
    heads_visible: int
    heads_received: int
    total: int
    outcome: str
    callbacks: int
    reusable: int


def batch(host):
    return b"HEAD /first" + host + b"".join(
        f"GET /{i}".encode() + host[:-2] + b"X-Pad: " + b"x" * 7500 + b"\r\n\r\n" for i in range(COUNT - 1))


def read_exact(peer, expected):
    data = bytearray()
    while len(data) < len(expected):
        part = peer.recv(len(expected) - len(data))
        if not part:
            raise ValueError(f"EOF after {len(data)} of {len(expected)} expected bytes")
        data.extend(part)
    if data != expected:
        raise ValueError("unexpected request bytes")


def blocked(sender, peer, proc):
    import fcntl

    deadline = time.monotonic() + GUARD
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise ValueError(f"client exited before pressure, exit {proc.returncode}")
        queued, = struct.unpack("i", fcntl.ioctl(sender, SIOCOUTQNSD, bytes(4)))
        if queued > 0 and select.select([peer], [], [], 0)[0]:
            if peer.recv(1, socket.MSG_PEEK) != b"H":
                raise ValueError("expected the start of HEAD")
            # Exclude a single transient sample as the receive queue fills.
            time.sleep(0.025)
            queued, = struct.unpack("i", fcntl.ioctl(sender, SIOCOUTQNSD, bytes(4)))
            if queued > 0 and proc.poll() is None:
                return queued
        time.sleep(0.002)
    raise ValueError("no evidence of queued bytes")


def verify(mode, limit, expected, received, drained, visible, queued, line):
    status, count, ready, elapsed = line.split()
    row = Observation(mode, limit, int(elapsed), queued, drained, visible, len(received),
                      received[:visible].count(b"\r\n\r\n"), received.count(b"\r\n\r\n"),
                      len(expected), status, int(count), int(ready))
    if not 0 <= drained <= visible <= row.received or row.elapsed_us <= 0:
        raise ValueError(f"invalid progress counts {row}")
    if queued <= 0 or received != expected[:len(received)]:
        raise ValueError(f"missing pressure or incorrect prefix {row}")
    if mode == "resume":
        if (row.outcome, row.callbacks, row.reusable) != ("complete", COUNT, 1) or received != expected:
            raise ValueError(f"batch did not resume {row}")
    else:
        outcome = "cancelled" if mode == "cancel" else "timeout"
        if (row.outcome, row.callbacks, row.reusable) != (outcome, 0, 0):
            raise ValueError(f"expected retirement {row}")
        if row.heads_received == 0 or len(received) >= len(expected):
            raise ValueError(f"expected HEAD followed by an incomplete batch {row}")
        if (mode == "slow") != (drained > 0):
            raise ValueError(f"unexpected progress {row}")
        # A tolerance for timer granularity and scheduling. A race with a
        # reset or an immediate refusal cannot establish deadline expiry.
        if not limit * 900 <= row.elapsed_us <= limit * 2000:
            raise ValueError(f"outside the timeout observation window {row}")
    return row


def exchange(command, mode, capture=None):
    if sys.platform != "linux":
        raise ValueError("pipeline pressure requires Linux TCP queue observation")
    if mode not in (*MODES, "cancel"):
        raise ValueError("unknown pressure mode")
    limit = RESUME_MS if mode == "resume" else DEADLINE_MS
    with socket.socket() as listener, socket.socket() as sender:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(GUARD)
        address = listener.getsockname()
        host = f" HTTP/1.1\r\nHost: 127.0.0.1:{address[1]}\r\n\r\n".encode()
        expected = batch(host)
        sender.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SEND_BUFFER)
        sender.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, MSS)
        sender.connect(address)
        args = [*command, str(address[1]), str(limit)]
        if mode == "cancel":
            args.append(mode)
        with listener.accept()[0] as peer, subprocess.Popen(args, stdin=sender, stdout=subprocess.PIPE) as proc:
            peer.settimeout(GUARD)
            try:
                queued = blocked(sender, peer, proc)
                sender.close()  # Only the client now owns the send direction.
                data = bytearray()
                if mode == "resume":
                    read_exact(peer, expected)
                    data.extend(expected)
                    peer.sendall(FINAL * COUNT)
                    read_exact(peer, b"GET /next" + host)
                    peer.sendall(CLOSE)
                    visible = drained = len(data)
                else:
                    if mode == "slow":
                        deadline = time.monotonic() + GUARD
                        while not select.select([listener], [], [], limit / 6000)[0]:
                            if time.monotonic() >= deadline or proc.poll() is not None:
                                raise ValueError("no fresh request during slow drain")
                            part = peer.recv(WINDOW)
                            if not part:
                                raise ValueError("old connection ended before recovery")
                            data.extend(part)
                    drained = len(data)
                    # The old peer stays blocked until a separate connection
                    # carries a fresh request. Replaying the batch would fail.
                    with listener.accept()[0] as fresh:
                        fresh.settimeout(GUARD)
                        read_exact(fresh, b"GET /fresh" + host)
                        # How much of the previous stream was readable at
                        # the observer after the fresh request arrived?
                        import fcntl
                        import termios
                        pending, = struct.unpack("i", fcntl.ioctl(peer, termios.FIONREAD, bytes(4)))
                        visible = drained + pending
                        fresh.sendall(CLOSE)
                        if fresh.recv(1):
                            raise ValueError("unexpected bytes after fresh request")
                output, _ = proc.communicate(timeout=GUARD)
                if proc.returncode:
                    raise ValueError(f"pressure adapter exit {proc.returncode}")
                while part := peer.recv(len(expected) + 1):
                    data.extend(part)
                    if len(data) > len(expected):
                        raise ValueError("unexpected bytes on original connection")
                row = verify(mode, limit, expected, data, drained, visible, queued, output.decode("ascii"))
                if capture is not None:
                    capture(row, bytes(data), host)
                return row
            finally:
                if proc.poll() is None:
                    proc.kill()


def check(command):
    for mode in MODES:
        exchange(command, mode)
    return len(MODES)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cancel", action="store_true", help="also test caller cancellation")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    for mode in (*MODES, "cancel") if args.cancel else MODES:
        print(json.dumps(asdict(exchange(args.command, mode))))
