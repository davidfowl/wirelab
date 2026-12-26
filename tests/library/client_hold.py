"""Check that the public clients close a connection they will not use again.

The other tests end the client process right after a failure, and that closes the socket for
it. Here the process stays alive and never closes the client, so the peer sees the end only
if the library closes."""
import os
import socket
import subprocess
import sys

from tests.library.client_rules import OK, TIMEOUT, Exchange, length, read
from tests.library.clients import STREAMING

SOON = 5  # The adapter waits one second for a reply, then stays alive for 30.
KEPT = 0.5
KINDS = ("send", "pipeline")

# name, reply, whether the peer ends its side after the reply
CASES = [
    ("closes after an invalid length", length(b"2x"), False),
    ("closes after a folded field", OK.replace(b"\r\n\r\n", b"\r\nX-A: one\r\n two\r\n\r\n"), False),
    ("closes after an HTTP/1.0 reply with Transfer-Encoding",
     b"HTTP/1.0 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n", False),
    ("closes after a cut body", OK[:-1], True),
    ("closes after a timeout", OK[:-1], False),
    ("closes after Connection: close", OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"), False),
    ("closes after bytes nobody asked for", OK + b"\r\n", False),
]


def exercise(command, kind, reply, ended, reusable):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(TIMEOUT)
        port = listener.getsockname()[1]
        with subprocess.Popen([*command, "--hold", str(port), kind], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                with listener.accept()[0] as peer:
                    peer.settimeout(TIMEOUT)
                    head = Exchange("GET", "/1").head(port)
                    actual = read(peer, len(head))
                    assert actual == head, f"sent {actual!r}"
                    peer.sendall(reply)
                    if ended:
                        peer.shutdown(socket.SHUT_WR)
                    said = proc.stdout.readline()
                    assert said == (b"ready\n" if reusable else b"closed\n"), f"the client says {said!r}"
                    assert proc.poll() is None, "the client process ended"
                    peer.settimeout(KEPT if reusable else SOON)
                    try:
                        end = peer.recv(1)
                    except ConnectionResetError:
                        end = b""
                    except TimeoutError:
                        end = None
                    assert end in (b"", None), f"sent {end!r}"
                    assert (end is None) == reusable, "closed the connection" if reusable else "left the connection open"
            finally:
                proc.kill()


def failures(command, cases=CASES):
    """One line for each case that does not hold."""
    found = []
    for kind in KINDS:
        for name, reply, ended, reusable in [("stays open after a good reply", OK, False, True),
                                             *((*case, False) for case in cases)]:
            try:
                exercise(command, kind, reply, ended, reusable)
            except (AssertionError, OSError, subprocess.SubprocessError) as error:
                found.append(f"{name}, {kind}: {error or type(error).__name__}")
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
        result = f"{len(CASES) * len(KINDS)} retired connections, each closed at once"
        print(name, *found, sep="\n  ") if found else print(name, result, flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
