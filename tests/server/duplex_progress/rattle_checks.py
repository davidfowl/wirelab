"""Target src/rattle/checks/duplex_progress.rs with the #175 controls."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import socket
import time

from .run import serial_control
from .wire import POST, TIMEOUT, control, cut, drive, head, serving


def callback_failure(server, mode):
    with serving([server, mode]) as (proc, address):
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            # In writer-error keep input pending until the failure is observed.
            # In both swallow cases give the reader the entire request.
            upload = b"" if mode == "writer-error" else b"ab"
            peer.sendall(POST.replace(b"POST / ", b"POST /overlap ") + upload)
            head(reader, b"HTTP/1.1 200 OK\r\n")
            control(address, "failed")
            # A failing reader can interrupt any prefix of the concurrent
            # write. Never accept a late write, final chunk or second reply.
            observed = reader.read()
            assert b"1\r\nx\r\n".startswith(observed), (mode, observed[:64])
        control(address, "stop")
        assert proc.wait(timeout=TIMEOUT) == 0
        counts = proc.stdout.read()
        assert counts == b"ApplicationFailed 1\ndrained 2 0\n", (mode, counts)


def pipeline(server):
    # A second request may already be in the original BufReader. The
    # joined writer cannot own any of those bytes (RFC 9112 §9.3.2).
    with serving([server]) as (proc, address):
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            fixed = POST.replace(b"Connection: close\r\n", b"") + b"ab"
            chunked = (b"POST /overlap HTTP/1.1\r\nHost: test\r\nTransfer-Encoding: chunked\r\n\r\n"
                       b"1\r\na\r\n1\r\nb\r\n0\r\nX-End: done\r\n\r\n")
            count = 12
            peer.sendall(chunked + fixed * count + POST + b"ab")
            peer.shutdown(socket.SHUT_WR)
            for i in range(count + 1):
                assert reader.readline() == b"HTTP/1.1 200 OK\r\n"
                assert reader.readline().startswith(b"Date: ")
                assert reader.readline() == b"Transfer-Encoding: chunked\r\n"
                assert reader.readline() == b"\r\n"
                if i == 0:
                    assert reader.readline() == b"800000\r\n"
                    assert reader.read(8 << 20) == b"x" * (8 << 20)
                    assert reader.read(2) == b"\r\n"
                else:
                    assert reader.read(12) == b"1\r\na\r\n1\r\nb\r\n"
                assert reader.read(5) == b"0\r\n\r\n"
            head(reader, b"HTTP/1.1 200 OK\r\n")
            assert reader.read() == b"1\r\na\r\n1\r\nb\r\n0\r\n\r\n"
        control(address, "stop")
        assert proc.wait(timeout=TIMEOUT) == 0
        assert proc.stdout.read() == f"drained {count + 3} 0\n".encode()


def blocked_writer(stack, address):
    peer = stack.enter_context(socket.socket())
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 131072)
    peer.settimeout(TIMEOUT)
    peer.connect(address)
    reader = stack.enter_context(peer.makefile("rb"))
    peer.sendall(POST.replace(b"POST / ", b"POST /overlap ") + b"ab")
    head(reader, b"HTTP/1.1 200 OK\r\n")
    assert reader.readline() == b"800000\r\n"
    assert reader.read(1) == b"x"
    return reader


def resources(proc, target=None):
    root = Path(f"/proc/{proc.pid}")
    deadline = time.monotonic() + TIMEOUT
    while True:
        current = tuple(len(list((root / folder).iterdir())) for folder in ("task", "fd"))
        if target is None or current == target:
            return current
        if time.monotonic() >= deadline:
            raise AssertionError((current, target))
        time.sleep(.01)


def two_slots(server):
    with serving([server]) as (proc, address):
        drive(address, 1)
        # The caller and two workers. Standard streams, the listener and the
        # two descriptors of the set where quiet connections wait (#270).
        baseline = resources(proc, (3, 6))
        with ExitStack() as stack:
            readers = []
            for n in (1, 2):
                readers.append(blocked_writer(stack, address))
                # Socket, graceful-stop handle and scoped writer per slot.
                resources(proc, (baseline[0] + n, baseline[1] + 3*n))
            for reader in readers:
                assert reader.read() == b"x" * ((8 << 20) - 1) + b"\r\n0\r\n\r\n"
        resources(proc, baseline)
        control(address, "stop")
        assert proc.wait(timeout=TIMEOUT) == 0
        assert proc.stdout.read() == b"drained 4 0\n"


def stop_writing(server):
    with serving([server]) as (proc, address), ExitStack() as stack:
        reader = blocked_writer(stack, address)
        control(address, "stop")
        # Don't drain the window until the server has joined the writer.
        assert proc.wait(timeout=TIMEOUT) == 0
        assert proc.stdout.read() == b"expired 1 1\n"
        prefix = cut(reader)
        assert len(prefix) < (8 << 20) - 1 and prefix == b"x" * len(prefix)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("server", type=Path)
    cli.add_argument("--serial-only", action="store_true", help="only replay the serial controls")
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    serial_control(args.server, "read-first", "first response chunk")
    serial_control(args.server, "write-first", "upload")
    if not args.serial_only:
        for check in (pipeline, two_slots, stop_writing):
            check(args.server)
            print(f"{check.__name__} passed", flush=True)
        for mode in ("writer-error", "swallow-read", "swallow-write"):
            callback_failure(args.server, mode)
            print(f"{mode} passed", flush=True)


if __name__ == "__main__":
    main()
