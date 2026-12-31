"""Reply while the upload is still arriving, with the same bytes from all three libraries.

Each host serves the same routes (src/rattle/checks/duplex.rs,
tests/library/csharp/DuplexHost.cs, tests/library/blood/duplex.blood).
Run with python -m tests.library.duplex [csharp] [blood] [rattle].
The expected differences between the libraries are in DIFFERENCES."""
from contextlib import contextmanager
from io import BytesIO
import select
import socket
import subprocess
import sys
import time

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact, reply
from tests.library.consumers import request
from tests.library.early_hints import NEXT, QUIET_SECONDS, check_date
from tests.library.handlers import APPS
from tests.library.outcomes import free_port

GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
OFFER = b"Connection: TE\r\nTE: trailers\r\n"
EXPECT = b"Expect: 100-continue\r\n"
CLOSE = b"Connection: close\r\n"
FIXED = b"Content-Length: 2\r\n"
CHUNKED = b"Transfer-Encoding: chunked\r\n"
LAST = b"0\r\n\r\n"
COMPLETE = b"0\r\nX-Complete: yes\r\n\r\n"
HINT = b"HTTP/1.1 103 Early Hints\r\nLink: </style.css>; rel=preload; as=style\r\n\r\n"
# The hosts in "body" and "write" mode allow this long for the upload or the reply.
SHORT_SECONDS = 0.6
# An upload earns one more second for this many content bytes (spec/TEARDOWN.md).
EARNING_BYTES = 65536
# Generous for a loaded machine, and far below the 30 second defaults.
ENDED_SECONDS = 8
BLOCKED_BYTES = 16 << 20

# evidence/check-rattle-duplex.py silences the assertions of its altered hosts.
HOST_STDERR = None

# Where the libraries do not send the same bytes. Each entry is checked, not skipped.
DIFFERENCES = {
    # Only Rattle writes a reason phrase on a refusal, as in tests/library/early_hints.py.
    "reason": {"csharp": b"", "rattle": b"Internal Server Error", "blood": b""},
    # A Blood handler sets the hint and the duplex reply on one response, so
    # the server refuses before any 103. In C# and Rattle the step after a
    # flushed hint returns the duplex reply, so the 103 is already sent.
    "hint before refusal": {"csharp": HINT, "rattle": HINT, "blood": b""},
    # Blood cannot reset a connection yet (#436). It closes on time, but if all
    # input was read then, the client is not told and the kernel keeps the reply.
    "client told": {"csharp": True, "rattle": True, "blood": False},
}


def chunk(data):
    return b"%x\r\n" % len(data) + data + b"\r\n"


def different(name, library):
    return DIFFERENCES[name]["rattle" if library == "rust" else library]


def receive(reader, data, label):
    equal(read_exact(reader, len(data)), data, label)


def quiet(peer, label):
    if select.select([peer], [], [], QUIET_SECONDS)[0]:
        raise ValueError(f"{label}: output or EOF too early: {peer.recv(64)!r}")


def head(reader, *fields):
    equal(line(reader), b"HTTP/1.1 200 OK", "status")
    check_date(reader)
    for field in fields:
        equal(line(reader), field, "field")
    equal(line(reader), b"", "end of head")


def chunked_head(reader, close=False, trailer=False):
    fields = [b"Connection: close"] if close else []
    fields.append(b"Transfer-Encoding: chunked")
    if trailer:
        fields.append(b"Trailer: X-Complete")
    head(reader, *fields)


def successor(reader):
    equal(line(reader), b"HTTP/1.1 204 ", "successor status")
    check_date(reader)
    equal(line(reader), b"Connection: close", "successor close")
    equal(line(reader), b"", "end of 204")
    eof(reader, "after the successor")


def eof(reader, label):
    # After a committed failure unread input can turn the close into a reset.
    try:
        rest = reader.read(64)
    except ConnectionResetError:
        rest = b""
    equal(rest, b"", f"EOF {label}")


def refused(reader, library, label):
    equal(line(reader), b"HTTP/1.1 500 " + different("reason", library), label)
    check_date(reader)
    equal(line(reader), b"Connection: close", "closing")
    equal(line(reader), b"Content-Length: 0", "empty body")
    equal(line(reader), b"", "end of fields")
    eof(reader, "after the refusal")


@contextmanager
def connect(port):
    with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
        yield peer, reader


def acknowledged(port, library, path, chunked):
    """Each record comes back before the next one is sent. Then the connection is reused."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", path, (CHUNKED if chunked else FIXED) + EXPECT + OFFER))
        receive(reader, GRANT, "grant before upload")
        if path == b"/echo":
            # The handler read nothing. The head does not wait for the upload.
            chunked_head(reader, trailer=True)
            quiet(peer, "after the head")
        peer.sendall(chunk(b"a") if chunked else b"a")
        if path != b"/echo":
            chunked_head(reader, trailer=True)
        receive(reader, chunk(b"a"), "first record")
        quiet(peer, "after the first record")
        if chunked:
            # RFC 9112 §7.1. The request ends at the last CRLF, not before.
            rest = chunk(b"b") + b"0\r\nX-End: yes\r\n\r\n"
            peer.sendall(rest[:-1])
            receive(reader, chunk(b"b"), "second record")
            quiet(peer, "before the end of the trailer section")
            peer.sendall(rest[-1:] + NEXT)
        else:
            peer.sendall(b"b" + NEXT)
            receive(reader, chunk(b"b"), "second record")
        receive(reader, chunk(b"end:%d" % chunked) + COMPLETE, "trailer count, last chunk and trailers")
        successor(reader)


def closing(port, library):
    """The request asks to close and does not accept trailers."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", b"Content-Length: 1\r\n" + CLOSE) + b"a")
        chunked_head(reader, close=True)
        receive(reader, chunk(b"a") + chunk(b"end:0") + LAST, "reply")
        eof(reader, "after a closing reply")


def empty(port, library):
    """A request without content is complete from the start."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"GET", b"/echo") + NEXT)
        chunked_head(reader)
        receive(reader, chunk(b"end:0") + LAST, "reply")
        successor(reader)


def ahead(port, library):
    """The reply starts before the client has sent any content."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/ahead", FIXED + EXPECT))
        receive(reader, GRANT, "grant before upload")
        chunked_head(reader)
        receive(reader, chunk(b"a"), "record before any upload")
        quiet(peer, "before the upload")
        peer.sendall(b"xy" + NEXT)
        receive(reader, chunk(b"b") + LAST, "record after the upload")
        successor(reader)


def incomplete(port, library, path, chunked):
    """The producer stops reading or fails. A whole upload and a successor are already queued."""
    with connect(port) as (peer, reader):
        body = chunk(b"a") + chunk(b"b") + LAST if chunked else b"ab"
        peer.sendall(request(b"POST", path, CHUNKED if chunked else FIXED) + body + NEXT)
        chunked_head(reader)
        receive(reader, chunk(b"a"), "the one record")
        eof(reader, "with no last chunk and no successor")


def truncated(port, library, chunked):
    """The upload ends early. The producer then tries to write."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", (CHUNKED if chunked else FIXED) + OFFER))
        peer.sendall(chunk(b"a") if chunked else b"a")
        chunked_head(reader, trailer=True)
        receive(reader, chunk(b"a"), "first record")
        if chunked:
            # Everything but the CRLF that ends the trailer section.
            peer.sendall(chunk(b"b") + b"0\r\nX-End: yes\r\n")
            receive(reader, chunk(b"b"), "second record")
        peer.shutdown(socket.SHUT_WR)
        eof(reader, "with no late record, last chunk or second status")


def malformed(port, library):
    """A bad chunk size after the head is committed cannot get a 400."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", CHUNKED) + chunk(b"a"))
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        peer.sendall(b"zz\r\n")
        eof(reader, "with no late record, last chunk or second status")


def refusals(port, library):
    """Requests that cannot have a duplex reply get one closing 500."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"HEAD", b"/echo") + NEXT)
        refused(reader, library, "HEAD")
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/status", FIXED) + b"ab" + NEXT)
        refused(reader, library, "a 204 has no content")
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/hint", FIXED) + b"ab" + NEXT)
        hint = different("hint before refusal", library)
        receive(reader, hint, "hint before refusal")
        refused(reader, library, "duplex after a hint")


def more_refusals(port, library):
    """Rattle also refuses the other statuses without content, and a tunnel."""
    for path in (b"/reset", b"/unchanged"):
        with connect(port) as (peer, reader):
            peer.sendall(request(b"POST", path, FIXED) + b"ab" + NEXT)
            refused(reader, library, path.decode())
    with connect(port) as (peer, reader):
        peer.sendall(b"CONNECT example.org:443 HTTP/1.1\r\nHost: example.org:443\r\n\r\n")
        refused(reader, library, "CONNECT")


def legacy(port, library):
    """RFC 9112 §6.1. An HTTP/1.0 client cannot read chunks. The close ends the reply."""
    with connect(port) as (peer, reader):
        peer.sendall(b"POST /echo HTTP/1.0\r\nHost: example.org\r\nContent-Length: 1\r\n\r\na")
        head(reader, b"Connection: close")
        receive(reader, b"aend:0", "HTTP/1.0 content")
        eof(reader, "after the HTTP/1.0 reply")


def second_client(port, library):
    """A reply waiting for its upload does not hold up another connection."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", FIXED) + b"a")
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        closing(port, library)
        peer.sendall(b"b" + NEXT)
        receive(reader, chunk(b"b") + chunk(b"end:0") + LAST, "rest of the first reply")
        successor(reader)


def buffered(port, library):
    """A buffered handler has no reader to lend."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", FIXED) + b"ab" + NEXT)
        refused(reader, library, "duplex from a buffered handler")


def stalled(port, library):
    """The client stops sending. The earlier deadline ends both directions."""
    with connect(port) as (peer, reader):
        start = time.monotonic()
        peer.sendall(request(b"POST", b"/echo", FIXED) + b"a")
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        eof(reader, "at the deadline")
        waited = time.monotonic() - start
    if not SHORT_SECONDS * 0.9 <= waited < ENDED_SECONDS:
        raise ValueError(f"closed after {waited:.2f} seconds, expected about {SHORT_SECONDS}")


def earned(port, library):
    """The time an upload earned before the transfer still counts (#101)."""
    with connect(port) as (peer, reader):
        start = time.monotonic()
        peer.sendall(request(b"POST", b"/take", b"Content-Length: %d\r\n" % (EARNING_BYTES + 2))
                     + bytes(EARNING_BYTES) + b"a")
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        eof(reader, "at the moved deadline")
        waited = time.monotonic() - start
    if not (SHORT_SECONDS + 1) * 0.9 <= waited < ENDED_SECONDS:
        raise ValueError(f"closed after {waited:.2f} seconds, expected about {SHORT_SECONDS + 1}")


def frozen(port, library):
    """After the transfer the deadline is fixed. Four more seconds of upload buy nothing (#101)."""
    size = 4 * EARNING_BYTES
    with connect(port) as (peer, reader):
        start = time.monotonic()
        peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % (size + 1)) + bytes(size))
        chunked_head(reader)
        reply = b""
        try:
            while part := peer.recv(1 << 16):
                reply += part
        except ConnectionResetError:
            pass
        waited = time.monotonic() - start
    if not SHORT_SECONDS * 0.9 <= waited < SHORT_SECONDS + 3:
        raise ValueError(f"closed {'late' if waited > SHORT_SECONDS else 'early'}, after {waited:.2f} seconds, expected about {SHORT_SECONDS}")
    if reply.count(b"\0") != size or reply.endswith(LAST):
        raise ValueError(f"expected {size} echoed bytes and no last chunk, got {reply.count(0)} and {reply[-16:]!r}")


def trickle(port, library):
    """A slow upload cannot keep the exchange open past the deadline."""
    with connect(port) as (peer, reader):
        start = time.monotonic()
        peer.sendall(request(b"POST", b"/echo", CHUNKED) + chunk(b"a"))
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        reply = b""
        peer.settimeout(0.15)
        while time.monotonic() - start < ENDED_SECONDS:
            try:
                part = peer.recv(4096)
            except socket.timeout:
                try:
                    peer.sendall(chunk(b"b"))
                except OSError:
                    break
                continue
            except ConnectionResetError:
                break
            if not part:
                break
            reply += part
        waited = time.monotonic() - start
    if not SHORT_SECONDS * 0.9 <= waited < ENDED_SECONDS:
        raise ValueError(f"closed after {waited:.2f} seconds, expected about {SHORT_SECONDS}")
    if reply.replace(chunk(b"b"), b"") != b"":
        raise ValueError(f"expected only echoed records before the close, got {reply[-64:]!r}")


def kernel(port, peer):
    """What the server's end holds: its state, the bytes unsent and the bytes unread."""
    ends = (f":{port:04X}", f":{peer:04X}")
    with open("/proc/net/tcp") as table:
        for line in table:
            field = line.split()
            if field[1].endswith(ends[0]) and field[2].endswith(ends[1]):
                return field[3], *(int(count, 16) for count in field[4].split(":"))
    return None


def silent_close(port, peer):
    """Whether the server has closed its end, with all input read and part of its reply unsent."""
    state, unsent, unread = kernel(port, peer.getsockname()[1]) or ("", 0, 0)
    # The FIN alone counts as one byte until the client has it.
    return state == "04" and unsent > 1 and unread == 0


# /outcomes returns host totals before counting this query. A client timeout
# alone cannot tell us whether the server already ended the exchange (#436).
OUTCOMES = ("Completed", "Rejected", "ApplicationFailed", "TransportFailed", "BodyTimeout", "ResponseTimeout")
REPORT_SECONDS = 2
REPORT_BYTES = 1024


def timeout_report(port, operation, start):
    """One independent observation before closing the stalled peer, only on failure."""
    now = time.monotonic()
    deadline = now + REPORT_SECONDS

    def remaining():
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    try:
        with socket.socket() as probe:
            probe.settimeout(remaining())
            probe.connect((HOST, port))
            probe.settimeout(remaining())
            probe.sendall(request(b"GET", b"/outcomes", CLOSE))
            response = bytearray()
            # The fixture returns a small fixed head and six decimal counters.
            while len(response) < REPORT_BYTES:
                probe.settimeout(remaining())
                part = probe.recv(REPORT_BYTES - len(response))
                if not part:
                    break
                response.extend(part)
            else:
                raise ValueError("oversized outcome report")
            remaining()
        _, _, body = response.partition(b"\r\n\r\n")
        reply(BytesIO(response), {"status": 200, "length": len(body)}, body)
        counts = body.split()
        if len(counts) != len(OUTCOMES) or not all(n.isdigit() for n in counts):
            raise ValueError("invalid outcome report")
        report = " ".join(f"{name}={int(n)}" for name, n in zip(OUTCOMES, counts))
    except (OSError, ValueError) as error:
        report = f"unavailable ({type(error).__name__})"
    return f"client {operation} timed out at {now - start:.2f}s, host /outcomes totals {report}"


def blocked(port, library):
    """The client uploads without reading. The reply cannot finish and must end at the deadline."""
    size = BLOCKED_BYTES
    with socket.socket() as peer:
        # A small receive buffer, so the echoed bytes soon have nowhere to go.
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        peer.settimeout(ENDED_SECONDS)
        peer.connect((HOST, port))
        start = time.monotonic()
        try:
            peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % size) + bytes(size))
        except socket.timeout:
            if silent_close(port, peer) and not different("client told", library):
                print(library, "closed without telling the client (#436)", flush=True)
                return
            state = kernel(port, peer.getsockname()[1])
            detail = timeout_report(port, "sendall", start)
            raise ValueError(f"the server was still open after the upload stalled: {state} ({detail})") from None
        except OSError:
            pass
        tail = b""
        try:
            while part := peer.recv(1 << 16):
                tail = (tail + part)[-16:]
        except socket.timeout:
            detail = timeout_report(port, "recv", start)
            raise ValueError(f"the server was still open after its output stalled ({detail})") from None
        except OSError:
            pass
        waited = time.monotonic() - start
    if tail.endswith(LAST) or waited >= ENDED_SECONDS:
        raise ValueError(f"expected an incomplete reply at the deadline, got {tail!r} after {waited:.2f} seconds")


def outcomes(port, library, *expected):
    """How the earlier exchanges on this host ended: completed, rejected, application failed,
    transport failed, body timeout, response timeout. Each query is itself completed."""
    deadline = time.monotonic() + REPORT_SECONDS
    queries = 0
    while True:
        with connect(port) as (peer, reader):
            peer.sendall(request(b"GET", b"/outcomes", CLOSE))
            reply = reader.read()
        counts = [int(n) for n in reply.rpartition(b"\r\n\r\n")[2].split()]
        wanted = [expected[0] + queries, *expected[1:]]
        # The report can come just before the server records a close the client already saw.
        if counts == wanted or time.monotonic() > deadline:
            equal(counts, wanted, "exchange outcomes")
            return
        queries += 1
        time.sleep(0.05)


def stopped(port, library, grace):
    """A graceful stop lets a duplex exchange finish within its grace period, and then ends it."""
    with connect(port) as (peer, reader):
        peer.sendall(request(b"POST", b"/echo", FIXED) + b"a")
        chunked_head(reader)
        receive(reader, chunk(b"a"), "first record")
        with connect(port) as (other, answer):
            other.sendall(request(b"GET", b"/stop"))
            chunked_head(answer, close=True)
            receive(answer, chunk(b"end:0") + LAST, "reply to the stop request")
            eof(answer, "after the stop request")
        quiet(peer, "after the stop began")
        if grace:
            peer.sendall(b"b" + NEXT)
            receive(reader, chunk(b"b") + chunk(b"end:0") + LAST, "rest of the reply during the stop")
            eof(reader, "with no successor after the stop")
        else:
            eof(reader, "with no last chunk when the grace period ended")


CASES = {
    "normal": [
        ("fixed upload, each record acknowledged, head before upload, reuse", acknowledged, b"/echo", False),
        ("chunked upload, held trailer end, request trailers, reuse", acknowledged, b"/echo", True),
        ("fixed upload resumed after a handler read", acknowledged, b"/first", False),
        ("chunked upload resumed after a handler read", acknowledged, b"/first", True),
        ("Connection: close without trailers", closing),
        ("request without content", empty),
        ("reply before any upload", ahead),
        ("producer stopped reading a fixed upload", incomplete, b"/early", False),
        ("producer stopped reading a chunked upload", incomplete, b"/early", True),
        ("producer failed after a fixed upload", incomplete, b"/fail", False),
        ("producer failed after a chunked upload", incomplete, b"/fail", True),
        ("fixed upload cut short", truncated, False),
        ("chunked upload cut before the last CRLF", truncated, True),
        ("malformed chunk after the head", malformed),
        ("HEAD, 204 and hint refusals", refusals),
        ("HTTP/1.0 reply without chunks", legacy),
        ("second client during a waiting reply", second_client),
        ("17 completed, 3 rejected, 7 application failures", outcomes, 17, 3, 7, 0, 0, 0),
    ],
    "buffered": [("buffered handler refusal", buffered), ("1 application failure", outcomes, 0, 0, 1, 0, 0, 0)],
    "body": [("stalled upload at the body deadline", stalled), ("slow upload at the body deadline", trickle),
             ("time earned before the transfer", earned), ("no time earned after the transfer", frozen),
             ("unread reply at the body deadline", blocked), ("5 body timeouts", outcomes, 0, 0, 0, 0, 5, 0)],
    "write": [("stalled upload at the write deadline", stalled), ("slow upload at the write deadline", trickle),
              ("unread reply at the write deadline", blocked), ("3 response timeouts", outcomes, 0, 0, 0, 0, 0, 3)],
}
# Only the Rattle host has these modes. The C# and Blood versions are in tests/server/duplex.
# "hosted" repeats the normal cases on a transport that sends nothing before a flush.
RATTLE_CASES = {
    "hosted": [*CASES["normal"], ("205, 304 and CONNECT refusals", more_refusals)],
    "stop": [("reply finished during a graceful stop", stopped, True)],
    "expire": [("reply cut off at the end of the grace period", stopped, False)],
}


@contextmanager
def host(library, mode):
    port = free_port()
    with child([*APPS[library][0], "--duplex", str(port), mode], port,
               stdout=subprocess.DEVNULL, stderr=HOST_STDERR) as proc:
        deadline = time.monotonic() + TIMEOUT
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"{library} duplex host exited with {proc.returncode}")
            try:
                socket.create_connection((HOST, port), TIMEOUT).close()
                break
            except ConnectionRefusedError:
                if time.monotonic() > deadline:
                    raise TimeoutError("duplex host startup") from None
                time.sleep(0.05)
        yield port
        if mode in ("stop", "expire"):
            # The host checks the shutdown result and the outcomes, then exits.
            equal(proc.wait(ENDED_SECONDS), 0, "exit status after the stop")


# The cases in which the client sends its whole upload and the producer reads it.
COMPLETE_UPLOADS = (acknowledged, closing, empty, ahead, second_client)


def run(library, only=None, report=print):
    """Run every case, or only the cases whose function is in `only`."""
    for mode, cases in (CASES if library in ("csharp", "blood") else CASES | RATTLE_CASES).items():
        cases = [entry for entry in cases if only is None or entry[1] in only]
        if not cases:
            continue
        with host(library, mode) as port:
            for prior, (label, case, *arguments) in enumerate(cases):
                try:
                    case(port, library, *arguments)
                except (ValueError, OSError) as error:
                    # A filtered run may have omitted some of the prior exchanges.
                    context = f" ({prior} earlier {mode} cases)" if case is blocked else ""
                    raise ValueError(f"{library} {mode}: {label}: {error or type(error).__name__}{context}") from error
                report(library, mode, "passed", label, flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["csharp", "blood", "rattle"]:
        run(name)
    print("expected differences:", ", ".join(DIFFERENCES), flush=True)
