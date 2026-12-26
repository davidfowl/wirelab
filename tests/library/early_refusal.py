"""A request is refused when a line shows that it is bad, not when its head ends.

The client sends a head up to the bad line, then nothing more, and keeps the
connection open. The refusal must arrive well before the head deadline of
10 seconds. A client that is still sending must be able to read it. When a
request has several faults, the first bad line decides (#230). See
spec/TEARDOWN.md."""
import socket
import sys
import time

from tests.interop import server
from tests.library.handlers import APPS
from tests.library.targets import replies

SECONDS = 3  # Far below the 10 s head deadline, far above a busy machine's delays.
QUIET = 0.3
GET = b"GET /ok HTTP/1.1\r\nHost: x\r\n"
POST = b"POST /ok HTTP/1.1\r\nHost: x\r\n"
CHUNKED = POST + b"Transfer-Encoding: chunked\r\n\r\n"
HUGE = b"Content-Length: 1000000000000000000000\r\n"

# (what, everything the client sends, the answer)
CASES = [
    ("a target that is only a query", b"GET ? HTTP/1.1\r\n", 400),
    ("a target with an escaped slash first", b"GET %2F HTTP/1.1\r\n", 400),
    ("a target that is an escaped NUL", b"GET %00 HTTP/1.1\r\n", 400),
    ("an asterisk for GET", b"GET * HTTP/1.1\r\n", 400),
    ("a target that is a host name", b"GET www.host.com HTTP/1.1\r\n", 400),
    ("the same with an unknown method", b"CUSTOM www.host.com HTTP/1.1\r\n", 400),
    ("a bad escape in the target", b"GET /% HTTP/1.1\r\n", 400),
    ("a bad host in an absolute target", b"GET http://a..b/ HTTP/1.1\r\n", 400),
    ("a bad host in an https target", b"GET https://a..b/ HTTP/1.1\r\n", 400),
    ("CONNECT without a port", b"CONNECT a HTTP/1.1\r\n", 400),
    ("another major version", b"GET / HTTP/2.0\r\n", 505),
    ("a bad target under HTTP/1.0", b"GET ? HTTP/1.0\r\n", 400),
    ("a bad Host", b"GET /ok HTTP/1.1\r\nHost: a..b\r\n", 400),
    ("a second Host", GET + b"Host: x\r\n", 400),
    ("a length too large to count", POST + HUGE, 413),
    ("a length one past 16 MiB", POST + b"Content-Length: 16777217\r\n", 413),
    ("a length that is not a number", POST + b"Content-Length: x\r\n", 400),
    ("a second length", POST + b"Content-Length: 1\r\nContent-Length: 2\r\n", 400),
    ("a list of lengths", POST + b"Content-Length: 1, 1\r\n", 400),
    ("a second Transfer-Encoding", POST + b"Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked\r\n", 400),
    ("an empty element in Transfer-Encoding", POST + b"Transfer-Encoding: chunked,\r\n", 400),
    ("Transfer-Encoding under HTTP/1.0", b"POST /ok HTTP/1.0\r\nTransfer-Encoding: chunked\r\n", 400),
    ("a second Authorization", GET + b"Authorization: Basic a\r\nAuthorization: Basic a\r\n", 400),
    ("two credentials in one field", GET + b"Authorization: Basic a, Basic b\r\n", 400),
    ("chunked named in TE", GET + b"TE: chunked\r\n", 400),
    ("a bad Upgrade", GET + b"Upgrade: a/\r\n", 400),
    ("a bad Connection option", GET + b"Connection: a b\r\n", 400),
    ("a bad Expect", POST + b"Expect: a b\r\n", 400),
    ("a field line without a colon", GET + b"x\r\n", 400),
    ("a trailer with a forbidden name", CHUNKED + b"0\r\nHost: x\r\n", 400),
]
# Faults on two lines. The rest of the head is sent too.
ORDER = [
    ("a bad target, then a length too large to count", b"GET ? HTTP/1.1\r\nHost: x\r\n" + HUGE, 400),
    ("a bad target and another major version", b"GET ? HTTP/2.0\r\nHost: x\r\n", 505),
    ("a length too large to count, then a second Host", POST + HUGE + b"Host: x\r\n", 413),
    ("a second Host, then a length too large to count", POST + b"Host: x\r\n" + HUGE, 400),
    ("a length too large to count and no Host", b"POST /ok HTTP/1.1\r\n" + HUGE, 413),
    ("a length too large to count beside chunked", POST + b"Transfer-Encoding: chunked\r\n" + HUGE, 413),
    ("a length over this listener's limit, then a second Host", POST + b"Content-Length: 4\r\nHost: x\r\n", 400),
    ("a length over this listener's limit and an unknown expectation", POST + b"Content-Length: 4\r\nExpect: x\r\n", 417),
    ("an unknown coding and an unknown expectation", POST + b"Transfer-Encoding: gzip, chunked\r\nExpect: x\r\n", 501),
    ("an unknown expectation, then a second Host", POST + b"Expect: x\r\nHost: x\r\n", 400),
    ("CONNECT with no tunnel and a length over the limit", b"CONNECT a:1 HTTP/1.1\r\nHost: a:1\r\nContent-Length: 4\r\n", 501),
    ("a bad field, then more than 100 fields", GET + b"x\r\n" + b"X: x\r\n" * 101, 400),
    ("more than 100 fields, then a bad one", GET + b"X: x\r\n" * 101 + b"x\r\n", 431),
    ("an https target, then a second Host", b"GET https://x/ok HTTP/1.1\r\nHost: x\r\nHost: x\r\n", 400),
    ("an https target and a length too large to count", b"POST https://x/ok HTTP/1.1\r\nHost: x\r\n" + HUGE, 413),
    ("an https target and a length over the limit", b"POST https://x/ok HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n", 413),
    ("an https target and an unknown expectation", b"POST https://x/ok HTTP/1.1\r\nHost: x\r\nExpect: x\r\n", 417),
]
# Nothing is wrong yet, so the server must wait.
WAIT = [
    ("a good request line", b"GET /ok HTTP/1.1\r\n"),
    ("an https target, which another line may still outrank", b"GET https://x/ok HTTP/1.1\r\nHost: x\r\n"),
    ("a length over this listener's limit", POST + b"Content-Length: 4\r\n"),
    ("a bad line that has not ended", b"GET ? HTTP/1.1"),
]


def names():
    """Every name evidence/RFC9112.md may cite from this file."""
    return {case[0] for case in CASES + ORDER + WAIT}


def read(peer):
    data = b""
    while chunk := peer.recv(65536):
        data += chunk
    return data


def refused(port, wire, status, later=b""):
    with socket.create_connection(("127.0.0.1", port), 6) as peer:
        peer.settimeout(SECONDS)
        start = time.monotonic()
        peer.sendall(wire)
        if later:
            # The refusal is on its way while the client still sends.
            time.sleep(.02)
            peer.sendall(later)
        try:
            data = read(peer)
        except socket.timeout:
            raise AssertionError(f"no refusal and close in {SECONDS} s") from None
        except ConnectionResetError:
            raise AssertionError("the refusal was lost to a reset") from None
        assert time.monotonic() - start < SECONDS, "the refusal was late"
    got = replies(data)
    assert [reply[0] for reply in got] == [status], f"status {[reply[0] for reply in got]}, expected {status}"
    assert b"connection: close" in [line.lower() for line in got[0][1]], "the refusal does not announce the close"


def check(name):
    command, port = APPS[name]
    failures = []

    def run(what, function, *values):
        try:
            function(port, *values)
        except (AssertionError, OSError) as error:
            failures.append(f"{name}: {what}: {error or type(error).__name__}")

    def waits(port, wire):
        with socket.create_connection(("127.0.0.1", port), 6) as peer:
            peer.sendall(wire)
            peer.settimeout(QUIET)
            try:
                data = peer.recv(100)
            except socket.timeout:
                return
            raise AssertionError(f"answered {data[:30]!r} before the head ended")

    with server(command + [str(port)], port):
        for what, wire, status in CASES:
            run(what, refused, wire, status)
            # The same with 32 KiB more behind it, some at once and some later.
            more = b"X-More: " + b"m" * 1000 + b"\r\n"
            run(what + ", client still sending", refused, wire + more * 16, status, more * 16)
        for what, wire, status in ORDER:
            run(what, refused, wire + b"\r\n", status)
        for what, wire in WAIT:
            run(what, waits, wire)
        run("a good request afterwards", refused, GET + b"Connection: close\r\n\r\n", 200)
    assert not failures, "\n".join(failures)
    print(name, f"refused {len(CASES)} requests at their bad line, also while the client was sending, kept the order of {len(ORDER)} double faults "
          f"and waited on {len(WAIT)} unfinished heads", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for assertions")
    for language in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(language)
