"""Require each 103 on the wire before allowing the handler to continue.

Run with python -m tests.library.early_hints [csharp] [blood] [rattle]."""
from contextlib import contextmanager
from email.utils import format_datetime, parsedate_to_datetime
import os
import select
import socket
import subprocess
import sys

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact
from tests.library.consumers import request
from tests.library.handlers import APPS
from tests.library.outcomes import free_port

NEXT = request(b"GET", b"/next", b"Connection: close\r\n")
HINTS = ((b"</style.css>; rel=preload; as=style", b"next\n"),
         (b"</app.js>; rel=preload; as=script", b"finish\n"))
QUIET_SECONDS = 0.1
BLOOD_HOST = os.environ.get("BLOOD_HINTS", "tests/server/hints/blood/hints")
# Blood sends its 103s to an HTTP/1.0 client. RFC 9110 §15.2 forbids that. C# and
# Rattle send only the final reply. The check below records the Blood reply as it is
# today, so that a fix shows up here. See #110.
LEGACY_HINTS = {"blood"}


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


def rattle_command(library):
    # "rust" is the rustc build named by RUST_CHECKS, as in tests/library/handlers.py.
    return [*APPS[library][0], "--early-hints"]


@contextmanager
def host(library, mode="normal", limit=2):
    """Start one test host. C# listens on a port we choose. The others print theirs."""
    port = free_port() if library == "csharp" else 0
    if library == "csharp":
        command = [*APPS["csharp"][0], "--early-hints", str(port)]
    elif library == "blood":
        command = [BLOOD_HOST, mode, str(limit)]
    else:
        command = [*rattle_command(library), mode, str(limit)]
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for early hints listener")
        first = proc.stdout.readline(128)
        if library == "csharp":
            equal(first, b"ready\n", "listener startup")
        else:
            port = int(first)
        yield proc, port


def check(method, library="csharp"):
    with host(library, limit=3 if method == b"POST" else 2) as (proc, port):
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            exchange(peer, reader, proc.stdin, method)


def legacy(library):
    # RFC 9110 §15.2. An HTTP/1.0 client cannot read a 1xx reply. The handler
    # still runs every step, so both releases are written before the request.
    with host(library, "normal" if library in ("csharp", "blood") else "legacy") as (proc, port):
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(b"GET /hints HTTP/1.0\r\nHost: example.org\r\n\r\n")
            if library in LEGACY_HINTS:
                # This host takes one release at a time, after each 103 it sent.
                for link, release in HINTS:
                    hint = reader.readline() + reader.readline() + reader.readline()
                    if hint != b"HTTP/1.1 103 Early Hints\r\nLink: " + link + b"\r\n\r\n":
                        raise ValueError(f"{library} no longer sends 103 to HTTP/1.0. Update LEGACY_HINTS: {hint!r}")
                    proc.stdin.write(release)
                    proc.stdin.flush()
                equal(reader.readline(), b"HTTP/1.1 200 OK\r\n", "final status after the hints")
                return "still sends two 103s to HTTP/1.0 (#110)"
            proc.stdin.write(b"next\nfinish\n")
            proc.stdin.flush()
            reply = reader.read()
        if b" 103 " in reply:
            raise ValueError(f"a 103 reached an HTTP/1.0 client: {reply[:80]!r}")
        head, _, body = reply.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        equal(lines[0], b"HTTP/1.1 200 OK", "final status for HTTP/1.0")
        if not lines[1].startswith(b"Date: "):
            raise ValueError(f"expected Date, got {lines[1]!r}")
        equal(sorted(lines[2:]), [b"Connection: close", b"Content-Length: 5"], "fields for HTTP/1.0")
        equal(body, b"hello", "one final body, then EOF")
        if library != "csharp":
            equal(proc.wait(timeout=TIMEOUT), 0, "host exit")
            equal(list(map(int, proc.stdout.read().split())), [2, 1, 1, 0, 0], "callbacks, flushes and outcomes")
    return "sent HTTP/1.0 the final reply alone"


def run(library):
    for verb in (b"GET", b"HEAD", b"POST"):
        check(verb, library)
        print(library, verb.decode("ascii"), "passed two gated 103s, one final response, pipelined 204 and EOF", flush=True)
    print(library, legacy(library), flush=True)
    if library != "csharp":
        # The C# refusals run in tests/library/csharp/EarlyHintsChecks.cs, without a socket.
        from tests.server.hints import run as faults
        if library == "blood":
            faults.suite([BLOOD_HOST], b"HTTP/1.1 500 ")
        else:
            faults.suite(rattle_command(library), b"HTTP/1.1 500 Internal Server Error", rattle=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["csharp"]:
        run(name)
