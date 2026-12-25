"""The fixture-only CVE regressions, sent to the three public servers.

The tests under tests/framing and tests/server run against the protocol
fixtures. This file sends the same bytes, or the closest the hello examples
can express, to the servers an application gets from the public API. Each
row names the record, the request and every reply we expect. All three
servers must give the same answer. A refused request gets one reply with an
empty body and a close, and nothing after it is served.

Run `python -m tests.library.cve_public [csharp|blood|rattle]`. See
evidence/CVE-MATRIX.md for the records and evidence/check-cve-public.py for
the altered builds this test must catch."""
import socket
import sys
import time
from http.client import parse_headers
from io import BytesIO

from tests.interop import server
from tests.library.consumers import EXAMPLES

# Records this file cannot show on the public examples, and why.
NOT_SHOWN = {
    "CVE-2011-3192": "The rule counts the members of a Range field. The public servers do not serve ranges. "
                     "They hand Range to the handler and the hello examples ignore it. Only the fixture "
                     "application serves 206, so tests/server/range_checks.py stays the only test. "
                     "RANGE_IGNORED below checks that the examples do ignore the field.",
    "CVE-2017-7529": "The rule bounds range arithmetic. Same reason as CVE-2011-3192.",
    "CVE-2024-23326": "A rule for our client about a switch on a 200. No server reads this input.",
    "CVE-2026-43974": "A rule for our client about a 101 it did not ask for. No server reads this input.",
    "CVE-2025-55702": "A proxy rule. We have no proxy. Our client model is tests/models/pool_checks.py.",
}

HELLO = b"Hello World!"
BODY = b"01234"
MISSING = b"Not found"
MARK = b"MARK-7f3a"
# The successor. If a refused request leaves the connection open, this gets a second reply.
NEXT = b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
HEAD = b"POST /echo HTTP/1.1\r\nHost: x\r\n"
TE = b"Transfer-Encoding: chunked\r\n"
CHUNKS = b"5\r\n01234\r\n0\r\n\r\n"
QUIET = "quiet"  # The server must send nothing yet.
EOF = "eof"      # The client stops sending.
QUIET_SECONDS = 0.15

ECHO = [(200, BODY), (200, HELLO)]
BAD = [(400, None)]
# Well formed, but past the size or line limit of a field section (#109).
OVER = [(431, None)]


def post(fields, body=b"", target=b"/echo"):
    return b"POST " + target + b" HTTP/1.1\r\nHost: x\r\n" + fields + b"\r\n" + body


def coded(*values):
    """A chunked body after these Transfer-Encoding lines."""
    return post(b"".join(b"Transfer-Encoding: " + value + b"\r\n" for value in values), CHUNKS)


def chunked(body, target=b"/echo"):
    return post(TE, body, target)


def extension(line):
    """One chunk whose size line carries this extension."""
    return chunked(b"5" + line + b"\r\n01234\r\n0\r\n\r\n")


def trailer(lines):
    return chunked(b"5\r\n01234\r\n0\r\n" + lines + b"\r\n")


def fill(size):
    """A field section of exactly this many bytes, blank line included."""
    out, left = b"", size - 2
    while left:
        width = min(left, 8000) if left - min(left, 8000) != 2 else left - 8
        out += b"X:" + b"a" * (width - 4) + b"\r\n"
        left -= width
    assert len(out) + 2 == size
    return out


# (record, what, request, replies). The request is bytes, or a list of bytes, QUIET and EOF.
# Bytes get NEXT appended unless the list ends in EOF. A reply is (status, body). A body of
# None means a refusal: an empty body, a close and no further reply.
CASES = [
    # CVE-2022-35256. llhttp took a field line that did not end in CRLF. Every line of the
    # head ends in CR LF and nothing else. Fixture: tests/framing/line_checks.py.
    ("CVE-2022-35256", "a complete chunked POST with CRLF everywhere", chunked(CHUNKS), ECHO),
    ("CVE-2022-35256", "bare LF ends the request line", b"POST /echo HTTP/1.1\nHost: x\r\n" + TE + b"\r\n" + CHUNKS, BAD),
    ("CVE-2022-35256", "bare LF ends the Host line", b"POST /echo HTTP/1.1\r\nHost: x\n" + TE + b"\r\n" + CHUNKS, BAD),
    ("CVE-2022-35256", "bare LF ends the Transfer-Encoding line", HEAD + b"Transfer-Encoding: chunked\n\r\n" + CHUNKS, BAD),
    ("CVE-2022-35256", "bare LF is the empty line", HEAD + TE + b"\n" + CHUNKS, BAD),
    ("CVE-2022-35256", "bare LF hides a second field", post(b"X-A: 1\nContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-35256", "CR CR LF ends a field line", post(b"X-A: 1\r\r\nContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-35256", "NUL LF ends a field line", post(b"X-A: " + MARK + b"\0\nContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-35256", "bare CR inside a field value", post(b"X-A: 1\rContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-35256", "every line of a GET ends in bare LF", [b"GET / HTTP/1.1\nHost: x\n\n"], BAD),

    # CVE-2023-30589. llhttp let a lone CR end a field. A CR decides nothing until the next
    # byte arrives, also when that byte comes in a later read. More rows are added below.
    ("CVE-2023-30589", "CR then a letter where the empty line belongs", [HEAD + TE + b"\rX"], BAD),
    ("CVE-2023-30589", "CR without LF ends the request line", [b"GET / HTTP/1.1\rHost: x\r\n\r\n"], BAD),

    # CVE-2025-22871. Go took a bare LF after a chunk size. The size line ends in CR LF.
    ("CVE-2025-22871", "bare LF after a chunk size", chunked(b"5\n01234\r\n0\r\n\r\n"), BAD),
    ("CVE-2025-22871", "bare LF after a chunk extension", chunked(b"5;x=y\n01234\r\n0\r\n\r\n"), BAD),
    ("CVE-2025-22871", "bare LF after the last chunk size", chunked(b"5\r\n01234\r\n0\n\r\n"), BAD),
    ("CVE-2025-22871", "bare LF as the line after the last chunk", chunked(b"5\r\n01234\r\n0\r\n\n"), BAD),
    ("CVE-2025-22871", "CR CR LF after a chunk size", chunked(b"5\r\r\n01234\r\n0\r\n\r\n"), BAD),
    ("CVE-2025-22871", "CR then a letter after a chunk size", [chunked(b"5\r!")], BAD),
    ("CVE-2025-22871", "NUL LF after a chunk size", chunked(b"5\0\n01234\r\n0\r\n\r\n"), BAD),
    ("CVE-2025-22871", "a chunk extension with a quoted comma", chunked(b'5;x="a,b"\r\n01234\r\n0;fin\r\n\r\n'), BAD),

    # CVE-2025-43859. h11 skipped any two bytes after chunk data. Both must be CR LF, also
    # when the data itself ends in CR LF. The server must refuse without waiting for more.
    ("CVE-2025-43859", "chunk data that ends in CRLF, then its own CRLF", chunked(b"3\r\na\r\n\r\n0\r\n\r\n"), [(200, b"a\r\n"), (200, HELLO)]),
    ("CVE-2025-43859", "chunk data that ends in CRLF without its own CRLF", chunked(b"3\r\na\r\n0\r\n\r\n"), BAD),
    ("CVE-2025-43859", "two letters after chunk data", chunked(b"5\r\n01234XX0\r\n\r\n"), BAD),
    ("CVE-2025-43859", "bare LF after chunk data", chunked(b"5\r\n01234\n0\r\n\r\n"), BAD),
    ("CVE-2025-43859", "CR then a letter after chunk data", chunked(b"5\r\n01234\rX0\r\n\r\n"), BAD),
    ("CVE-2025-43859", "LF CR after chunk data", chunked(b"5\r\n01234\n\r0\r\n\r\n"), BAD),
    ("CVE-2025-43859", "nothing between chunk data and the next size", chunked(b"5\r\n012340\r\n\r\n"), BAD),
    ("CVE-2025-43859", "one wrong byte after chunk data and no more", [chunked(b"5\r\n01234X")], BAD),
    ("CVE-2025-43859", "CR and one wrong byte after chunk data and no more", [chunked(b"5\r\n01234\rX")], BAD),
    ("CVE-2025-43859", "a hidden request after chunk data",
     chunked(b"5\r\n01234XX0\r\n\r\nGET /" + MARK + b" HTTP/1.1\r\nHost: x\r\n\r\n"), BAD),

    # CVE-2022-32215. llhttp read a folded Transfer-Encoding line. A line that starts with
    # a space or a tab is refused. Fixture: tests/framing/section_checks.py.
    ("CVE-2022-32215", "a folded field line", post(b"X-A: a\r\n b\r\nContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-32215", "a field line folded with a tab", post(b"X-A: a\r\n\tb\r\nContent-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-32215", "a folded Transfer-Encoding", post(b"Transfer-Encoding:\r\n chunked\r\n", CHUNKS), BAD),
    ("CVE-2022-32215", "chunked folded onto a second line", post(b"Transfer-Encoding: gzip,\r\n chunked\r\n", CHUNKS), BAD),
    ("CVE-2022-32215", "a fold that hides a length", post(b"X-A: a\r\n Content-Length: 5\r\n", BODY), BAD),
    ("CVE-2022-32215", "a fold right after the request line", b"POST /echo HTTP/1.1\r\n Host: x\r\nHost: x\r\nContent-Length: 5\r\n\r\n" + BODY, BAD),
    ("CVE-2022-32215", "a folded trailer line", trailer(b"X-A: a\r\n b\r\n"), BAD),

    # CVE-2023-46589. Tomcat took an oversized trailer for the next request. A body is not
    # complete before the empty line after the trailers, and a trailer over a limit ends
    # the connection. The limits are 8192 bytes a line, 100 lines and 65536 bytes.
    ("CVE-2023-46589", "one trailer line", trailer(b"X-Note: end\r\n"), ECHO),
    ("CVE-2023-46589", "no reply before the empty line after a trailer",
     [chunked(b"5\r\n01234\r\n0\r\nX-Note: end\r\n"), QUIET, b"\r\n" + NEXT], ECHO),
    ("CVE-2023-46589", "no reply before the empty line after the last chunk",
     [chunked(b"5\r\n01234\r\n0\r\n"), QUIET, b"\r\n" + NEXT], ECHO),
    ("CVE-2023-46589", "the client stops before the empty line after a trailer",
     [chunked(b"5\r\n01234\r\n0\r\nX-Note: end\r\n"), EOF], BAD),
    ("CVE-2023-46589", "the client stops before the empty line after the last chunk", [chunked(b"5\r\n01234\r\n0\r\n"), EOF], BAD),
    ("CVE-2023-46589", "a trailer line of 8192 bytes", trailer(b"X:" + b"a" * 8190 + b"\r\n"), ECHO),
    ("CVE-2023-46589", "a trailer line of 8193 bytes", trailer(b"X:" + b"a" * 8191 + b"\r\n"), BAD),
    ("CVE-2023-46589", "100 trailer lines", trailer(b"X:\r\n" * 100), ECHO),
    ("CVE-2023-46589", "101 trailer lines", trailer(b"X:\r\n" * 101), OVER),
    ("CVE-2023-46589", "a trailer section of 65536 bytes", trailer(fill(65536)), ECHO),
    ("CVE-2023-46589", "a trailer section of 65537 bytes", trailer(fill(65537)), OVER),
    ("CVE-2023-46589", "a request hidden in an oversized trailer",
     trailer(b"X:" + b"a" * 8191 + b"\r\n\r\nGET /" + MARK + b" HTTP/1.1\r\nHost: x\r\n"), BAD),
    ("CVE-2023-46589", "a trailer line with no colon", trailer(b"Bad trailer\r\n"), BAD),
    ("CVE-2023-46589", "a length in the trailers", trailer(b"Content-Length: 5\r\n"), BAD),
    ("CVE-2023-46589", "a Transfer-Encoding in the trailers", trailer(b"Transfer-Encoding: chunked\r\n"), BAD),

    # CVE-2022-32213. llhttp did not check the whole Transfer-Encoding value. Every
    # member counts. chunked must come once and last. A coding we cannot decode before it
    # gets 501. Fixture: tests/framing/transfer_checks.py.
    ("CVE-2022-32213", "chunked in mixed case", coded(b"cHuNkEd"), ECHO),
    # Refused since the differential fuzzer showed that Go, nginx and h11 refuse it (#88).
    ("CVE-2022-32213", "empty list members around chunked", coded(b", chunked ,"), BAD),
    ("CVE-2022-32213", "chunked is not the last coding", coded(b"chunked, gzip"), BAD),
    ("CVE-2022-32213", "chunked, identity", coded(b"chunked, identity"), BAD),
    ("CVE-2022-32213", "a coding we cannot decode before chunked", coded(b"gzip, chunked"), [(501, None)]),
    ("CVE-2022-32213", "identity before chunked", coded(b"identity, chunked"), [(501, None)]),
    ("CVE-2022-32213", "only a coding that is not chunked", coded(b"gzip"), BAD),
    ("CVE-2022-32213", "a name that starts with chunked", coded(b"chunkedx"), BAD),
    ("CVE-2022-32213", "a name that ends with chunked", coded(b"xchunked"), BAD),
    ("CVE-2022-32213", "two names with a space and no comma", coded(b"chunked gzip"), BAD),
    ("CVE-2022-32213", "chunked with a parameter", coded(b"chunked;x=1"), BAD),
    ("CVE-2022-32213", "a parameter with no value before chunked", coded(b"x;a=,chunked"), BAD),
    ("CVE-2022-32213", "an open quote that swallows chunked", coded(b'x;a="unterminated,chunked'), BAD),
    ("CVE-2022-32213", "a quoted comma in a parameter before chunked", coded(b'custom ; x = "a,b;\\"c" , chunked'), [(501, None)]),
    ("CVE-2022-32213", "an empty Transfer-Encoding", coded(b""), BAD),
    ("CVE-2022-32213", "only commas in Transfer-Encoding", coded(b", ,"), BAD),
    ("CVE-2022-32213", "a chain we cannot decode, with a length too",
     post(b"Transfer-Encoding: gzip, chunked\r\nContent-Length: 5\r\n", BODY), BAD),

    # CVE-2024-1135. Gunicorn kept only one of several Transfer-Encoding lines. The lines
    # form one list, in order, and a second chunked is refused.
    ("CVE-2024-1135", "chunked twice in one line", coded(b"chunked, chunked"), BAD),
    ("CVE-2024-1135", "chunked on two lines", coded(b"chunked", b"chunked"), BAD),
    ("CVE-2024-1135", "chunked on two lines in different case", coded(b"Chunked", b"cHUNKED"), BAD),
    ("CVE-2024-1135", "chunked, then gzip on a second line", coded(b"chunked", b"gzip"), BAD),
    ("CVE-2024-1135", "gzip, then chunked on a second line", coded(b"gzip", b"chunked"), BAD),
    ("CVE-2024-1135", "chunked, gzip, chunked on three lines", coded(b"chunked", b"gzip", b"chunked"), BAD),
    ("CVE-2024-1135", "an empty line value, then chunked", coded(b"", b"chunked"), BAD),
    ("CVE-2024-1135", "a second Transfer-Encoding spelled in lower case",
     post(b"Transfer-Encoding: chunked\r\ntransfer-encoding: identity\r\n", CHUNKS), BAD),
    ("CVE-2024-1135", "a length between two Transfer-Encoding lines",
     post(b"Transfer-Encoding: chunked\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n", CHUNKS), BAD),

    # CVE-2022-22720. Apache kept a connection after it failed to discard a body. The hello
    # examples answer 404 to POST /missing and do not use its body. The body is still read
    # to its end, and a body that cannot be read ends the connection.
    # Fixture: tests/server/drain_checks.py.
    ("CVE-2022-22720", "an unused body with a length", post(b"Content-Length: 3\r\n", b"abc", b"/missing"), [(404, MISSING), (200, HELLO)]),
    ("CVE-2022-22720", "an unused chunked body with a trailer",
     chunked(b"3\r\nabc\r\n0\r\nX-Test: ok\r\n\r\n", b"/missing"), [(404, MISSING), (200, HELLO)]),
    ("CVE-2022-22720", "an unused body with a wrong byte after chunk data", chunked(b"3\r\nabcX", b"/missing"), BAD),
    ("CVE-2022-22720", "an unused body with a broken trailer", chunked(b"3\r\nabc\r\n0\r\nBad trailer\r\n\r\n", b"/missing"), BAD),
    ("CVE-2022-22720", "an unused body with a bad chunk size", chunked(b"z\r\nabc\r\n0\r\n\r\n", b"/missing"), BAD),
    ("CVE-2022-22720", "an unused body with a request where a chunk size belongs",
     chunked(b"3\r\nabc\r\n", b"/missing"), BAD),
    ("CVE-2022-22720", "an unused body cut short of its length",
     [post(b"Content-Length: 3\r\n", b"ab", b"/missing"), EOF], BAD),
    ("CVE-2022-22720", "an unused body cut inside a chunk", [chunked(b"3\r\nab", b"/missing"), EOF], BAD),
    ("CVE-2022-22720", "an unused body cut before its last chunk", [chunked(b"3\r\nabc\r\n", b"/missing"), EOF], BAD),
    ("CVE-2022-22720", "an unused body cut inside its trailer", [chunked(b"3\r\nabc\r\n0\r\nX-Test: ok\r\n", b"/missing"), EOF], BAD),
    # CVE-2025-55315. The advisory says only "request smuggling". The pinned Kestrel
    # has the fix behind a switch: it used to skip a chunk extension up to the next
    # line end, and now parses it strictly or refuses it. These are the inputs of its
    # own tests, RejectsInvalidChunkExtensions and AllowsValidChunkExtensions in
    # test/InMemory.FunctionalTests/ChunkedRequestTests.cs. We read them and did not
    # run Kestrel. By default Kestrel now refuses every extension, also a well-formed
    # one, and so do we. Its second list passes there only with a compatibility switch.
    *[("CVE-2025-55315", f"chunk extension {line!r} is refused", extension(line), BAD)
      for line in (b";\rxx", b";\nxx", b"; ", b";;;", b" ;", b";a,", b";a\n", b";a\r", b";hello world")],
    *[("CVE-2025-55315", f"well-formed chunk extension {line!r} is refused too", extension(line), BAD)
      for line in (b";a=b;b=c", b"; a=b", b";novalue", b";a;b", b";novalue;a=b", b";a=b;novalue", b';a=""',
                   b';a="hello world"', b';a="a\\"b"', b" ;a=b")],
    ("CVE-2025-55315", "a lone LF ends an extension in a first write", [HEAD + TE + b"\r\n1;\n", b"t"], BAD),

    # CVE-2026-88092. The advisory names no cause, and we could not find one. The
    # pinned Kestrel has one more smuggling fix behind a switch: it closes after a
    # request with both a length and chunked, where it used to keep the connection
    # (CloseConnectionAfterProcessingContentLengthPlusChunkedRequest in the same file).
    # Tying that fix to this record is our reading. We refuse such a request outright.
    ("CVE-2026-88092", "chunked with a length and keep-alive",
     post(TE + b"Connection: keep-alive\r\nContent-Length: 7\r\n", CHUNKS), BAD),
    ("CVE-2026-88092", "a length, then chunked", post(b"Content-Length: 5\r\n" + TE, CHUNKS), BAD),
    ("CVE-2026-88092", "a zero length with chunked", post(b"Content-Length: 0\r\n" + TE, CHUNKS), BAD),
]

# CVE-2023-30589, continued. Stop a write right after each CR of a valid request. The
# server must wait. A byte that is not LF then gets a 400. The real LF gets the echo.
# The CR inside the chunk data is data, so only the echo row uses that one.
WIRE = chunked(b'3\r\na\r\n\r\n0\r\nX-Test: ok\r\n\r\n')
DATA_CR = WIRE.index(b"a\r\n\r\n") + 2
for cut in [i + 1 for i, byte in enumerate(WIRE) if byte == 13]:
    place = f"after CR at byte {cut}"
    if cut != DATA_CR:
        CASES.append(("CVE-2023-30589", f"a wrong byte in a second write {place}", [WIRE[:cut], QUIET, b"!"], BAD))
    CASES.append(("CVE-2023-30589", f"the LF in a second write {place}", [WIRE[:cut], QUIET, WIRE[cut:] + NEXT],
                  [(200, b"a\r\n"), (200, HELLO)]))

# Rows where one public server answers differently from the table, with the issue that
# tracks it. The row then requires the recorded answer, so the entry must go when the
# server changes. Each of these servers gives its own fixture's answer.
DIFFERENCES = {}
assert all(any(what == row[1] for row in CASES) for what in DIFFERENCES)

# CVE-2011-3192 and CVE-2017-7529 are in NOT_SHOWN. These rows check the reason given
# there: the hello examples ignore Range and send the whole body.
RANGE_IGNORED = [
    ("one range", b"bytes=1-2"),
    ("17 overlapping ranges", b"bytes=" + b"0-," * 16 + b"0-"),
    ("a first byte far above 2^64", b"bytes=" + b"9" * 4000 + b"-"),
    ("a suffix far above 2^64", b"bytes=-" + b"9" * 4000),
]


def converse(port, steps):
    """Run the steps and return everything the server sent until it closed."""
    received = b""
    with socket.create_connection(("127.0.0.1", port), 5) as peer:
        for step in steps:
            if step == QUIET:
                peer.settimeout(QUIET_SECONDS)
                try:
                    early = peer.recv(65536)
                except socket.timeout:
                    continue
                except ConnectionResetError:
                    early = b""
                raise AssertionError("answered or closed before the request was complete: " + repr(early[:40]))
            if step == EOF:
                peer.shutdown(socket.SHUT_WR)
                continue
            try:
                peer.sendall(step)
            except OSError:
                pass  # The server may refuse and close before a long request is sent.
        peer.settimeout(5)
        try:
            while chunk := peer.recv(65536):
                received += chunk
        except ConnectionResetError:
            pass
        except socket.timeout:
            raise AssertionError("no reply and no close in 5 s") from None
    return received


def replies(received):
    """Split what the server sent into (status, fields, body)."""
    reader, found = BytesIO(received), []
    while line := reader.readline():
        assert line.startswith(b"HTTP/1.1 ") and line.endswith(b"\r\n"), f"not a status line: {line[:40]!r}"
        fields = parse_headers(reader)
        assert "Transfer-Encoding" not in fields and fields.get_all("Content-Length") is not None, "a reply with no length"
        size = int(fields["Content-Length"])
        body = reader.read(size)
        assert len(body) == size, "a reply shorter than its length"
        found.append((int(line.split()[1]), fields, body))
    return found


def check_case(port, request, expected, other=None):
    steps = [request + NEXT] if isinstance(request, bytes) else request
    start = time.monotonic()
    received = converse(port, steps)
    took = time.monotonic() - start
    assert took < 3, f"took {took:.1f} s"
    got = replies(received)
    assert got, "closed without a reply"
    shown = ", ".join(str(status) for status, _, _ in got)
    assert len(got) == len(expected), f"{len(got)} replies ({shown}), expected {len(expected)}"
    assert MARK not in received, "a reply repeats request bytes"
    for (status, fields, body), (wanted, content) in zip(got, expected):
        if other and content is None:
            assert status == other, f"status {status}, expected the recorded difference {other}"
        else:
            assert status == wanted, f"status {status}, expected {wanted}"
        if content is None:
            assert body == b"", f"the error reply has a body of {len(body)} bytes"
            assert (fields["Connection"] or "").lower() == "close", "the error reply does not announce the close"
        else:
            assert body == content, f"body {body[:40]!r}"


def check_ranges(port):
    for what, value in RANGE_IGNORED:
        got = replies(converse(port, [b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nRange: " + value + b"\r\n\r\n"]))
        assert len(got) == 1, f"Range with {what}: {len(got)} replies"
        status, fields, body = got[0]
        assert (status, body) == (200, HELLO), f"Range with {what}: status {status}, body {body[:40]!r}"
        assert "Content-Range" not in fields and "Accept-Ranges" not in fields, f"Range with {what}: a range field in the reply"


def check(name):
    command, port = EXAMPLES[name]
    failures = []
    with server(command + [str(port)], port):
        for record, what, request, expected in CASES:
            try:
                check_case(port, request, expected, DIFFERENCES.get(what, {}).get(name))
            except AssertionError as error:
                failures.append(f"{name}, {record}, {what}: {error}")
        try:
            check_ranges(port)
        except AssertionError as error:
            failures.append(f"{name}, {error}")
        try:
            check_case(port, b"", [(200, HELLO)])
        except (AssertionError, OSError) as error:
            failures.append(f"{name}: no reply after the malformed requests: {error}")
    assert not failures, "\n".join(failures)
    refused = sum(expected[-1][1] is None for _, _, _, expected in CASES)
    records = len({record for record, *_ in CASES})
    print(name, f"{len(CASES)} requests for {records} records: {refused} refused with one empty reply and a close,",
          f"{len(CASES) - refused} served with the successor, {len(RANGE_IGNORED)} Range fields ignored, then served a GET.",
          f"{sum(name in row for row in DIFFERENCES.values())} recorded differences", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
