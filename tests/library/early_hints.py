"""Require each 103 on the wire before allowing the handler to continue."""
from email.utils import format_datetime, parsedate_to_datetime
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact
from tests.library.consumers import request
from tests.library.handlers import APPS
from tests.library.outcomes import free_port

NEXT = request(b"GET", b"/next", b"Connection: close\r\n")
HINTS = ((b"</style.css>; rel=preload; as=style", b"next\n"),
         (b"</app.js>; rel=preload; as=script", b"finish\n"))
QUIET_SECONDS = 0.1


def check_date(reader):
    value = line(reader)
    date = parsedate_to_datetime(value.removeprefix(b"Date: ").decode("ascii"))
    equal(value, b"Date: " + format_datetime(date, usegmt=True).encode("ascii"), "IMF-fixdate")


def exchange(peer, reader, control, method):
    if method == b"POST":
        peer.sendall(request(method, b"/hints", b"Content-Length: 3\r\nExpect: 100-continue\r\n"))
        equal(line(reader), b"HTTP/1.1 100 Continue", "upload grant")
        equal(line(reader), b"", "end of 100")
        peer.sendall(b"abc" + NEXT)
    else:
        peer.sendall(request(method, b"/hints") + NEXT)

    for link, release in HINTS:
        equal(line(reader), b"HTTP/1.1 103 Early Hints", "interim status")
        equal(line(reader), b"Link: " + link, "isolated hint")
        equal(line(reader), b"", "end of 103")
        # An unbuffered reader leaves any prematurely sent bytes visible to select.
        if select.select([peer], [], [], QUIET_SECONDS)[0]:
            raise ValueError(f"output or EOF before {release.strip()!r}: {peer.recv(32)!r}")
        control.write(release)
        control.flush()

    # RFC 9112 §§6.3 and 9.2. Both hints belong to the original request.
    # The HEAD response advertises five bytes but the next status follows immediately.
    equal(line(reader), b"HTTP/1.1 200 OK", "final status")
    check_date(reader)
    equal(line(reader), b"Content-Length: 5", "representation length")
    equal(line(reader), b"", "end of 200")
    if method != b"HEAD":
        equal(read_exact(reader, 5), b"hello", "final body")
    equal(line(reader), b"HTTP/1.1 204 ", "successor status")
    check_date(reader)
    equal(line(reader), b"Connection: close", "successor close")
    equal(line(reader), b"", "end of 204")
    equal(reader.read(1), b"", "EOF")


def check(method):
    port = free_port()
    command = [*APPS["csharp"][0], "--early-hints", str(port)]
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for early hints listener")
        equal(proc.stdout.readline(128), b"ready\n", "listener startup")
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            exchange(peer, reader, proc.stdin, method)


if __name__ == "__main__":
    for verb in (b"GET", b"HEAD", b"POST"):
        check(verb)
        print(verb.decode("ascii"), "passed two gated 103s, one final response, pipelined 204 and EOF")
