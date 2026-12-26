"""Negotiate and serialize optional handler trailers. Check the untouched next response."""
import io
import socket
import sys
from collections import Counter

from tests.interop import server
from tests.library.consumers import request, response
from tests.library.handlers import APPS, TIMEOUT
from tests.library.response_limits import check_head, start

# RFC 9110 §5.6.2. This expectation is also checked against FieldWire.tchar.
TCHAR = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&'*+-.^_`|~"
OFFER = b"Connection: TE\r\nTE: trailers\r\n"
ONE = b"X-Field: X-Note\r\n"
NOTE = [(b"X-Note", b"end")]
PADDING = (b"X-Pad", b"x")
NEXT = request(b"GET", b"/200")


class DeclarationMismatch(AssertionError):
    """A complete response and successor passed, but the announcement differed."""


def named_case(names, **options):
    return dict(metadata=b"".join(b"X-Field: " + name + b"\r\n" for name in names),
                fields=[(name, b"end") for name in names], **options)


def cases(language=None):
    for size in (0, 1, 9, 10, 15, 16, 255, 256, 4095, 4096, 65535, 65536):
        yield dict(size=size)
    for offer, accepted in (
        (b"", False),
        (b"TE: trailers\r\n", False),
        (b"Connection: TE\r\n", False),
        (b"Connection: TE\r\nTE: gzip\r\n", False),
        (b'Connection: TE\r\nTE: foo;p="a, trailers, b"\r\n', False),
        (b"Connection: other\r\nConnection: tE\r\nTE: gzip\r\nTE: Trailers\r\n", True),
        (b"TE: tRaIlErS, gzip;q=0.8\r\nConnection: foo, TE\r\n", True),
    ):
        yield dict(offer=offer, chunked=accepted)
    yield dict(metadata=b"", fields=[], chunked=False)
    for method in (b"GET", b"HEAD"):
        for status in (200, 204, 205, 304):
            yield dict(method=method, status=status, size=0, chunked=status == 200 and method == b"GET")
    for status in range(200, 600):
        if status not in (200, 204, 205, 304):
            # A 426 needs a protocol to name, and this listener has none.
            yield dict(status=status, size=0, reject=status == 426)
    yield dict(method=b"HEAD", size=257, chunked=False)
    yield named_case((b"X-Note", b"Server-Timing", b"x-NOTE", b"Content-Digest", b"Repr-Digest"))
    for close in (False, True):
        room = 96 if close else 97  # Date, Transfer-Encoding, Trailer, optional Connection
        for delta in (-1, 0, 1):
            yield dict(headers=room + delta, close=close, reject=delta > 0)
    yield from budget_cases()
    # Name and list punctuation must be distinguished before serialization.
    # The fixture constructs the candidate from a number so the request
    # parser never sees that character as part of an incoming field name.
    for offer in (OFFER, b""):
        yield named_case((b"X-A", b"X-B"), offer=offer, chunked=bool(offer))
        yield dict(offer=offer, metadata=b"X-Field: X-A, X-B\r\n", reject=True)
        for n in range(256):
            yield dict(offer=offer, chunked=bool(offer), metadata=b"X-Char: %d\r\n" % n,
                       fields=[(b"X-A%cB" % n, b"end")], reject=n not in TCHAR)
    for invalid in (b"X-Invalid: yes\r\n", b"X-Field: Content-Length\r\n", b"X-Field: Host\r\n",
                    b"X-Field: Connection\r\n", b"X-Field: x-bad name\r\n", b"X-Field: Authorization\r\n",
                    b"X-Field: Transfer-Encoding\r\n", b"X-Field: Trailer\r\n"):
        for offer in (OFFER, b""):
            yield dict(metadata=ONE + invalid, offer=offer, reject=True)
    if language == "csharp":
        # Even when the peer declines trailers, the handler's metadata
        # must fit the same field count, line and section limits.
        for case in budget_cases():
            yield dict(case, offer=b"", chunked=False)
        yield from csharp_declarations()


def budget_cases():
    for delta in (-1, 0, 1):
        count = 100 + delta
        yield dict(metadata=b"X-Tails: %d\r\n" % count, fields=[PADDING] * count, reject=delta > 0)
        # The name also has to fit in the generated Trailer declaration.
        n = 8192 - len(b"Trailer: X-") + delta
        yield dict(metadata=b"X-Long: %d\r\n" % n, fields=[(b"X-" + b"n" * n, b"")], reject=delta > 0)
        full = 8192 - len(b"X-Pad: ")
        last = 65536 - 7 * (8192 + 2) - len(b"X-Pad: \r\n\r\n")
        for widths in ([full + delta], [full] * 7 + [last + delta]):
            yield dict(metadata=b"".join(b"X-Width: %d\r\n" % n for n in widths),
                       fields=[(b"X-Pad", b"x" * n) for n in widths], reject=delta > 0)


def csharp_declarations():
    # Only ASCII letters fold. '^' and '~' differ by the same bit as 'A'
    # and 'a', but remain distinct tokens. Keep the first spelling in the
    # declaration and every spelling in the actual trailer section.
    standard = [b"sErVer-Timing", b"CONTENT-digest", b"repr-DIGEST"]
    many = [b"X-Trace-%02d" % i for i in reversed(range(64))]
    names = standard + [b"X-A^", b"x-a~"] + many + [many[-1].lower(), many[0].lower()]
    names += [name.swapcase() for name in reversed(standard)]
    yield named_case(names)

    # Both distinct names fit individually. Count the separator exactly
    # once and exclude the repeated name from the declaration budget.
    first = b"X-" + b"a" * 4096
    room = 8192 - len(b"Trailer: " + first + b", X-")
    for delta in (-1, 0, 1):
        names = [first, first.swapcase(), b"X-" + b"b" * (room + delta)]
        for offer in (OFFER, b""):
            yield named_case(names, offer=offer, chunked=bool(offer), reject=delta > 0)


def check(address, *, metadata=ONE, fields=NOTE, method=b"GET", status=200, size=3, offer=OFFER,
          headers=0, close=False, chunked=True, reject=False):
    controls = b"X-Body: %d\r\nX-Headers: %d\r\n" % (size, headers)
    if close:
        controls += b"Connection: close\r\n"
    batch = request(method, b"/tails/%d" % status, offer + controls + metadata)
    with socket.create_connection(address, timeout=TIMEOUT) as sock, sock.makefile("rb") as reader:
        sock.sendall(batch if close else batch + NEXT)
        wire = reader.read()
    if reject:
        assert check_head(wire, 500, True, []) == b""
        return "rejected"
    if not chunked:
        rest = check_head(wire, status, close, [], size=size)
        if method == b"GET":
            assert rest[:size] == b"b" * size
            rest = rest[size:]
    else:
        head, rest = wire.split(b"\r\n\r\n", 1)
        lines = head.split(b"\r\n")
        assert lines.pop(0) + b"\r\n" == start(status)
        assert lines.pop(0).startswith(b"Date: ")
        names = {}
        for name, _ in fields:
            names.setdefault(name.lower(), name)
        assert lines[-2] == b"Transfer-Encoding: chunked"
        declared = lines[-1]
        wanted = b"Trailer: " + b", ".join(names.values())
        expected = [b"X-Pad: x"] * headers + [b"Connection: close"] * close
        assert Counter(lines[:-2]) == Counter(expected)
        assert len(lines) + 1 <= 100 and len(head) + 4 <= 65536
        data = (b"%x\r\n" % size + b"b" * size + b"\r\n") if size else b""
        block = b"".join(k + b": " + v + b"\r\n" for k, v in fields) + b"\r\n"
        framed = data + b"0\r\n" + block
        assert rest.startswith(framed)
        rest = rest[len(framed):]
    if close:
        assert not rest
    else:
        successor = io.BytesIO(rest)
        assert response(successor, 200, b"abc").get_all("X-Test") == ["planned"]
        assert not successor.read()
    if chunked and declared != wanted:
        raise DeclarationMismatch(wanted, declared)
    return "chunked" if chunked else "fixed or bodyless"


def run(language):
    command, port = APPS[language]
    counts = Counter()
    with server(command + [str(port)], port):
        for index, case in enumerate(cases(language)):
            try:
                counts[check(("127.0.0.1", port), **case)] += 1
            except Exception as error:
                raise RuntimeError((language, index, str(case)[:175])) from error
    print(language, dict(counts), flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for wire assertions")
    for language in sys.argv[1:] or ("csharp", "blood", "rattle"):
        run(language)
