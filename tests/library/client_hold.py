"""Check that the public clients close a connection they will not use again.

The other tests end the client process right after a failure, and that closes the socket for
it. Here the process stays alive and never closes the client, so the peer sees the end only
if the library closes."""
import os
import select
import socket
import subprocess
import sys
import time

from tests.library.client_rules import OK, TIMEOUT, Exchange, length, read
from tests.library.clients import STREAMING

SOON = 5  # How long the peer waits for the end.
PATIENCE = 20  # How long the client waits for a reply, so that no other case can pass by its timeout.
KEPT = 0.5
KINDS = ("send", "pipeline")

# name, reply, whether the peer ends its side after the reply, seconds until the client gives up
CASES = [
    ("closes after an invalid length", length(b"2x"), False, PATIENCE),
    ("closes after a folded field", OK.replace(b"\r\n\r\n", b"\r\nX-A: one\r\n two\r\n\r\n"), False, PATIENCE),
    ("closes after an HTTP/1.0 reply with Transfer-Encoding",
     b"HTTP/1.0 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n", False, PATIENCE),
    ("closes after an HTTP/1.0 reply", OK.replace(b"/1.1", b"/1.0"), False, PATIENCE),
    ("closes after an HTTP/1.0 reply that would stay",
     b"HTTP/1.0 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok", False, PATIENCE),
    ("closes after a cut body", OK[:-1], True, PATIENCE),
    ("closes after a timeout", OK[:-1], False, 1),
    ("closes after Connection: close", OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"), False, PATIENCE),
    ("closes after bytes nobody asked for", OK + b"\r\n", False, PATIENCE),
]
LATE = "closes when bytes came while idle"


def over(peer):
    """The client closed both directions. After a mere FIN it would still take what we write."""
    peer.settimeout(SOON)
    try:
        assert (end := peer.recv(1)) == b"", f"sent {end!r}"
        for _ in range(SOON * 20):
            peer.sendall(b"x")
            time.sleep(0.05)
    except (ConnectionResetError, BrokenPipeError):
        return
    except TimeoutError:
        raise AssertionError("left the connection open") from None
    raise AssertionError("ended only its sending side")


def exercise(command, kind, reply, ended, limit, reusable):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        with subprocess.Popen([*command, "--hold", str(port), kind, str(limit * 1000)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(TIMEOUT)
                    head = Exchange("GET", "/1").head(port)
                    actual = read(peer, len(head))
                    assert actual == head, f"sent {actual!r}"
                    peer.sendall(reply)
                    if ended:
                        peer.shutdown(socket.SHUT_WR)
                    assert select.select([proc.stdout], [], [], SOON)[0], "the client says nothing"
                    said = proc.stdout.readline()
                    assert said == (b"ready\n" if reusable else b"closed\n"), f"the client says {said!r}"
                    if kind == "again":
                        peer.sendall(b"\r\n")
                        time.sleep(0.05)  # They have to reach the other socket.
                        proc.stdin.write(b"\n")
                        proc.stdin.flush()
                        assert proc.stdout.readline() == b"refused\n", "used the connection again"
                    elif reusable:
                        assert not select.select([peer], [], [], KEPT)[0], "closed the connection"
                        return
                    if ended:
                        peer.settimeout(SOON)
                        assert ending(peer) == b"", "sent something"
                    else:
                        over(peer)
                    assert proc.poll() is None, "the client process ended"
            finally:
                proc.kill()


def ending(peer):
    try:
        return peer.recv(1)
    except ConnectionResetError:
        return b""
    except TimeoutError:
        raise AssertionError("left the connection open") from None


def failures(command, first=False):
    """One line for each case that does not hold, or only the first one."""
    found = []
    runs = [(f"{case[0]}, {kind}", kind, *case[1:], False) for case in CASES for kind in KINDS]
    runs += [(f"stays open after a good reply, {kind}", kind, OK, False, PATIENCE, True) for kind in KINDS]
    for name, *run in [(LATE, "again", OK, False, PATIENCE, True), *runs]:
        try:
            exercise(command, *run)
        except (AssertionError, OSError, subprocess.SubprocessError) as error:
            found.append(f"{name}: {error or type(error).__name__}")
            if first:
                break
    return found


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    # "rust" is a rustc build of the Rattle checks. It carries no native verdict.
    commands = dict(STREAMING, rust=[os.environ.get("RUST_CHECKS", "")])
    failed = False
    for name in sys.argv[1:] or STREAMING:
        found = failures(commands[name])
        failed |= bool(found)
        result = f"{len(CASES) * len(KINDS) + 1} retired connections, each closed at once"
        print(name, *found, sep="\n  ") if found else print(name, result, flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
