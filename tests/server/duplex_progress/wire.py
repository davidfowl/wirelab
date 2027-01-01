"""Shared TCP schedules for the progress adapter in each language."""
from contextlib import ExitStack, contextmanager
import select
import socket
import subprocess

TIMEOUT = 6
POST = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 2\r\nConnection: close\r\n\r\n"


def head(reader, status):
    observed = reader.readline()
    assert observed == status, (status, observed)
    assert reader.readline().startswith(b"Date: ")
    assert reader.readline() == b"Connection: close\r\n"
    if status.startswith(b"HTTP/1.1 200 "):
        assert reader.readline() == b"Transfer-Encoding: chunked\r\n"
    assert reader.readline() == b"\r\n"


@contextmanager
def paused(address):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(POST)
        head(reader, b"HTTP/1.1 200 OK\r\n")
        peer.sendall(b"a")
        assert reader.read(6) == b"1\r\na\r\n"
        yield peer, reader


def control(address, path):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(f"GET /{path} HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n".encode("ascii"))
        peer.shutdown(socket.SHUT_WR)
        head(reader, b"HTTP/1.1 204 \r\n")
        assert reader.read() == b""


def cut(reader):
    """What arrives of a reply that the server gave up on. It may reset the connection (#436)."""
    data = bytearray()
    try:
        while part := reader.read1():
            data += part
    except ConnectionResetError:
        pass
    return bytes(data)


class Stalled(TimeoutError):
    """A control must time out in the specified operation, after a valid head."""


def overlap(address, mode):
    # A drain-first implementation never sends the first chunk. A write-first
    # implementation fills its send queue while this client is still uploading.
    size = 8 * 1024 * 1024
    blocked = mode == "blocked"
    length = 2 if blocked else size
    route = "blocked" if blocked else "overlap"
    header = f"POST /{route} HTTP/1.1\r\nHost: test\r\nContent-Length: {length}\r\nConnection: close\r\n\r\n"
    with socket.socket() as peer:
        peer.settimeout(TIMEOUT)
        for option in (socket.SO_RCVBUF, socket.SO_SNDBUF):
            peer.setsockopt(socket.SOL_SOCKET, option, 131072)
        peer.connect(address)
        with peer.makefile("rb") as reader:
            peer.sendall(header.encode("ascii") + (b"ab" if blocked else b""))
            head(reader, b"HTTP/1.1 200 OK\r\n")
            if blocked:
                # Leave the receive window full until ended reports ResponseTimeout.
                drive(address, 1)
                control(address, "timeout")
            try:
                assert reader.readline() == f"{size:x}\r\n".encode("ascii")
                assert reader.read(1) == b"x"
            except TimeoutError as error:
                raise Stalled("first response chunk") from error
            if mode in ("incomplete", "uncancelled"):
                # RFC 9112 §8. Stop reading until the failed drain retires
                # its writer, well before the normal 30 s deadline.
                peer.shutdown(socket.SHUT_WR)
                if mode == "uncancelled":
                    control(address, "pending")
                    return
                control(address, "rejected")
            if blocked or mode == "incomplete":
                # Both clients stopped reading and are owed the rest. C# resets
                # either one. Rattle closes the incomplete one normally.
                prefix = cut(reader)
                assert len(prefix) < size - 1 and prefix == b"x" * len(prefix), (
                    "expected only a partial chunk, no terminator or second status", len(prefix), prefix[-64:])
                return
            try:
                peer.sendall(b"y" * size)
            except TimeoutError as error:
                raise Stalled("upload") from error
            peer.shutdown(socket.SHUT_WR)
            assert reader.read(size - 1) == b"x" * (size - 1)
            assert reader.read() == b"\r\n0\r\n\r\n"


def drive(address, count):
    for _ in range(count):
        with paused(address) as (peer, reader):
            peer.sendall(b"b")
            peer.shutdown(socket.SHUT_WR)
            assert reader.read() == b"1\r\nb\r\n0\r\n\r\n"


@contextmanager
def serving(command):
    with subprocess.Popen(command, stdout=subprocess.PIPE) as proc, ExitStack() as stack:
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("listener startup")
        yield proc, ("127.0.0.1", int(proc.stdout.readline()))


def trial(server, held=0, *, mode=None, count=0, measure=None):
    command = [server, mode] if mode else [server]
    with serving(command) as (proc, address), ExitStack() as stack:
        if held:
            _, stalled = stack.enter_context(paused(address))
        warmup = 64 if count else 1
        if mode:
            overlap(address, mode)
        else:
            drive(address, warmup)
        sample = measure(address, proc.pid, count) if count else None
        control(address, "stop")
        if held:
            assert cut(stalled) == b"", "cancelled upload published a terminal chunk or second reply"
        assert proc.wait(timeout=TIMEOUT) == 0
        outcome = "expired" if held else "drained"
        expected = f"{outcome} {warmup + count + 1} {held}\n".encode()
        if mode == "blocked":
            # Completed exchanges are the independent echo, timeout check and stop.
            expected = b"ResponseTimeout 1\ndrained 3 0\n"
        if mode == "incomplete":
            expected = b"Rejected 1\ndrained 2 0\n"
        observed = proc.stdout.read()
        assert observed == expected, (expected, observed)
        return sample
