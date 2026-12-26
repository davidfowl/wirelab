"""Which authority a handler sees, and what an https target gets on a cleartext listener.

RFC 9112 §3.2.2: for an absolute-form target the origin server ignores the
received Host field and uses the host of the target. RFC 9110 §7.4: a request
for an https resource that arrives without TLS is refused, and 421 is the
status for it. See spec/TARGETS.md."""
import socket
import sys

from tests.interop import server
from tests.library.handlers import APPS

HOST = b"Host: a.test\r\n"
PROBE = b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n"


def ask(port, wire):
    with socket.create_connection(("127.0.0.1", port), 6) as peer:
        peer.settimeout(6)
        peer.sendall(wire)
        data = b""
        try:
            while chunk := peer.recv(65536):
                data += chunk
        except ConnectionResetError:
            pass
        except socket.timeout:
            raise AssertionError(f"no close in 6 s after {wire[:60]!r}, got {data[:60]!r}") from None
    return data


def replies(data):
    """Split replies that all carry a Content-Length."""
    found = []
    while data:
        head, _, data = data.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        size = next(int(line.split(b":")[1]) for line in lines if line.lower().startswith(b"content-length:"))
        found.append((int(lines[0][9:12]), lines[1:], data[:size]))
        data = data[size:]
    return found


# What is sent, the authority the handler must be given, and the Host field it
# must find among the headers. No answer may show the ignored field.
SEEN = [
    ("origin-form", b"%s HTTP/1.1\r\n" + HOST, b"a.test", b"a.test"),
    ("absolute-form, same host", b"http://a.test%s HTTP/1.1\r\n" + HOST, b"a.test", b"a.test"),
    ("absolute-form, another host", b"http://b.test%s HTTP/1.1\r\n" + HOST, b"b.test", b"b.test"),
    ("absolute-form, another host and port", b"http://b.test:8088%s HTTP/1.1\r\n" + HOST, b"b.test:8088", b"b.test:8088"),
    ("absolute-form, port only in Host", b"http://a.test%s HTTP/1.1\r\nHost: a.test:8088\r\n", b"a.test", b"a.test"),
    ("absolute-form, scheme in capitals", b"HTTP://b.test%s HTTP/1.1\r\n" + HOST, b"b.test", b"b.test"),
    ("absolute-form, address literal", b"http://[::1]:80%s HTTP/1.1\r\n" + HOST, b"[::1]:80", b"[::1]:80"),
    ("absolute-form, HTTP/1.0 with Host", b"http://b.test%s HTTP/1.0\r\n" + HOST, b"b.test", b"b.test"),
    ("absolute-form, HTTP/1.0 without Host", b"http://b.test%s HTTP/1.0\r\n", b"b.test", b""),
]
MISDIRECTED = [
    ("https target", b"GET https://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target in capitals", b"GET HTTPS://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target in mixed case", b"GET hTtPs://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target with port 443", b"GET https://a.test:443/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target for another host", b"GET https://b.test/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target without a path", b"GET https://a.test HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target with only a query", b"GET https://a.test?q HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target, HEAD", b"HEAD https://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target, OPTIONS for the server", b"OPTIONS https://a.test HTTP/1.1\r\n" + HOST + b"\r\n"),
    ("https target, HTTP/1.0", b"GET https://a.test/ok HTTP/1.0\r\n\r\n"),
    ("https target with a body", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Content-Length: 3\r\n\r\nabc"),
    ("https target with a chunked body", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"),
    ("https target that waits for 100", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Expect: 100-continue\r\nContent-Length: 3\r\n\r\n"),
]
# 421 is the last refusal. A request with another fault keeps the answer for it.
OTHER = [
    ("https target without Host", b"GET https://a.test/ok HTTP/1.1\r\n\r\n", 400),
    ("https target with two Host fields", b"GET https://a.test/ok HTTP/1.1\r\n" + HOST * 2 + b"\r\n", 400),
    ("https target with a bad host", b"GET https://a..test/ok HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("https target without a host", b"GET https:///ok HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("https target with a bad path", b"GET https://a.test/% HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("https target with a bad length", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Content-Length: x\r\n\r\n", 400),
    ("https target with a body over the limit", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Content-Length: 4\r\n\r\n", 413),
    ("https target with an unknown expectation", b"POST https://a.test/ok HTTP/1.1\r\n" + HOST + b"Expect: x\r\nContent-Length: 3\r\n\r\n", 417),
    ("one slash after https", b"GET https:/a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("a scheme that only starts like https", b"GET httpsx://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("ftp target", b"GET ftp://a.test/ok HTTP/1.1\r\n" + HOST + b"\r\n", 400),
    ("https URL inside an origin-form path", b"GET /ok?u=https://a.test/ HTTP/1.1\r\n" + HOST + b"Connection: close\r\n\r\n", 200),
    ("https URL inside an http target", b"GET http://a.test/ok?u=https://a.test/ HTTP/1.1\r\n" + HOST + b"Connection: close\r\n\r\n", 200),
]

# RFC 3986 §7.3. An encoded NUL is refused wherever a target can hold one.
# The first seven are the cases of #229.
NUL = [(f"an encoded NUL: {target.decode()}", b"GET " + target + b" HTTP/1.1\r\n" + HOST + b"\r\n", 400) for target in (
    b"/%00", b"/%00%00", b"/%E8%00%84", b"/%E8%85%00", b"/%F3%00%82%86", b"/%F3%85%00%82", b"/%F3%85%82%00",
    b"/ok?q=%00", b"/ok?%00", b"http://a.test/%00", b"http://a.test/ok?q=%00", b"http://a.test?%00", b"http://a%00.test/ok",
    b"/%000", b"/%25%00", b"/%0", b"/ok?%0")]
NUL.append(("an encoded NUL in Host", b"GET /ok HTTP/1.1\r\nHost: a%00\r\n\r\n", 400))
# Other escapes stay as they are, also ones that look alike or spell %00 when decoded once.
NUL += [(f"not an encoded NUL: {target.decode()}", b"GET " + target + b" HTTP/1.1\r\n" + HOST + b"Connection: close\r\n\r\n", 200) for target in (
    b"/ok?%2500", b"/ok?%01", b"/ok?%10", b"/ok?%0a", b"/ok?%0A%0D", b"/ok?00", b"/ok?%2F00", b"http://a.test/ok?%2500")]


def names():
    """Every name evidence/RFC9112.md may cite from this file."""
    return {case[0] for case in SEEN + MISDIRECTED + OTHER + NUL}


def check(name):
    command, port = APPS[name]
    with server(command + [str(port)], port):
        for label, wire, authority, host in SEEN:
            for path, expected in ((b"/authority", authority), (b"/host", host)):
                got = replies(ask(port, b"GET " + wire % path + b"Connection: close\r\n\r\n"))
                assert [(status, body) for status, _, body in got] == [(200, expected)], \
                    f"{name}: {label}: {path.decode()} gave {[(s, b) for s, _, b in got]}, expected {expected!r}"
        # The authority of one request must not stay for the next.
        for path in (b"/authority", b"/host"):
            got = replies(ask(port, b"GET http://b.test" + path + b" HTTP/1.1\r\n" + HOST + b"\r\n" +
                                    b"GET " + path + b" HTTP/1.1\r\n" + HOST + b"\r\n"))
            assert [body for _, _, body in got] == [b"b.test", b"a.test"], f"{name}: two targets on one connection: {got}"
        for label, wire in MISDIRECTED:
            # The successor would get its own reply if the connection stayed open.
            got = replies(ask(port, wire + PROBE))
            assert [status for status, _, _ in got] == [421], f"{name}: {label}: status {[s for s, _, _ in got]}"
            _, lines, body = got[0]
            fields = sorted(line.lower() for line in lines if not line.lower().startswith(b"date: "))
            assert len(lines) == 3 and fields == [b"connection: close", b"content-length: 0"] and body == b"", f"{name}: {label}: {lines} {body}"
        for label, wire, status in OTHER + NUL:
            got = [s for s, _, _ in replies(ask(port, wire))]
            assert got == [status], f"{name}: {label}: status {got}, expected {status}"
    print(name, f"gave the handler one authority for {len(SEEN)} targets, refused {len(MISDIRECTED)} https targets with 421, "
          f"gave {len(OTHER)} other requests their own answer and judged {len(NUL)} encoded bytes", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for assertions")
    for language in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(language)
